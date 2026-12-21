"""Interviewer: everything that talks to the user.

`ask_user` is a plain function, not a node: the node that needs answers calls it, so
the graph continues from that node. It must run before any LLM call or other side
effect in the calling node, because the node re-runs from the top on resume.
"""

from typing import Any, Literal, assert_never

from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END
from langgraph.store.base import BaseStore
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field

from src.config import MODEL_NAME
from src.history import (
    load_history,
    save_accepted_plan,
    save_facts,
    save_feedback,
    user_id_from,
)
from src.safety import reports_emergency, stop_for_emergency
from src.state import AppState, Interaction, Question, planning_round_reset, reason_key

FOLLOWUP_QUESTIONS_PROMPT = (
    "You are the interviewer of a training assistant. The planner is missing the "
    "information listed below, which only the user can provide. Turn each item into one "
    "short, friendly question for the user.\n"
    "- id: a short snake_case key naming the fact (e.g. 'knee_injury').\n"
    "- options: a few predefined choices when the answer is naturally a choice, "
    "otherwise an empty list for a free-text answer.\n"
    "Ask only what is listed and ask nothing twice. Known user facts are given so you "
    "do not ask for them again."
)

VERDICT_ID = "verdict"
# The verdict question id and its reason key must not clash with LLM-made fact ids.
_RESERVED_IDS = {VERDICT_ID, reason_key(VERDICT_ID)}

ACCEPT_PLAN = "Accept plan"
REJECT_PLAN = "Reject plan"
IMPROVE_DRAFT = "Improve the plan"
ACCEPT_DRAFT = "Accept draft"
# Verdict answers that set plan_accepted to True.
_ACCEPTING_ANSWERS = {ACCEPT_PLAN, ACCEPT_DRAFT}

_INITIAL_POLL: list[Question] = [
    {
        "id": "sport",
        "text": "Which sport do you want to train for?",
        "options": [],
        "kind": "fact",
    },
    {
        "id": "level",
        "text": "What is your current level?",
        "options": ["Beginner", "Intermediate", "Advanced"],
        "kind": "fact",
    },
    {
        "id": "days_per_week",
        "text": "How many days per week can you train?",
        "options": [],
        "kind": "fact",
    },
    {
        "id": "goal",
        "text": "What is your main goal?",
        "options": [],
        "kind": "fact",
    },
]


class QuestionDraft(BaseModel):
    id: str = Field(description="Short snake_case key naming the fact being asked for.")
    text: str = Field(description="The question shown to the user.")
    options: list[str] = Field(
        default_factory=list,
        description="Predefined choices; empty means a free-text answer.",
    )


class FollowupQuestions(BaseModel):
    questions: list[QuestionDraft]


def _followup_llm() -> Any:
    return ChatGoogleGenerativeAI(model=MODEL_NAME).with_structured_output(FollowupQuestions)


def ask_initial_poll(
    state: AppState, config: RunnableConfig, store: BaseStore
) -> Command[Literal["create_plan", "__end__"]]:
    """Asks the preset poll and starts a planning round (-> create_plan)."""
    interaction: Interaction = {"plan": None, "questions": list(_INITIAL_POLL)}
    update = ask_user(interaction, config, store)
    if update.get("emergency_notice"):
        return Command(update=update, goto=END)
    return Command(
        update={
            **update,
            **planning_round_reset(),
            "log": ["ask_initial_poll: asked the initial poll", *update["log"]],
        },
        goto="create_plan",
    )


def ask_followup_poll(
    state: AppState, config: RunnableConfig, store: BaseStore
) -> AppState:
    """Turns the planner's information gaps into questions, shown with the draft plan.

    Only prepares pending_interaction; `create_plan` asks it. Asking here would re-run
    the LLM on resume and could produce different questions than the ones answered.
    """
    gaps = state.get("information_gaps") or []
    if not gaps:
        raise ValueError("ask_followup_poll: no information_gaps in state")

    known_facts = load_history(store, user_id_from(config))["user_facts"]
    facts = "\n".join(f"- {key}: {value}" for key, value in known_facts.items())
    missing = "\n".join(f"- {gap['topic']}: {gap['description']}" for gap in gaps)
    result: FollowupQuestions = _followup_llm().invoke(
        [
            ("system", FOLLOWUP_QUESTIONS_PROMPT),
            ("human", f"Known user facts:\n{facts or '- (none)'}\n\nMissing information:\n{missing}"),
        ]
    )

    questions: list[Question] = [
        {
            "id": f"fact_{draft.id}" if draft.id in _RESERVED_IDS else draft.id,
            "text": draft.text,
            "options": draft.options,
            "kind": "fact",
        }
        for draft in result.questions
    ]

    plan = state.get("plan")
    draft_plan = plan if plan is not None and plan["is_draft"] else None
    if draft_plan is not None:
        questions.append(
            {
                "id": VERDICT_ID,
                "text": "This is a draft. Do you want to improve it with your answers or accept it as is?",
                "options": [IMPROVE_DRAFT, ACCEPT_DRAFT],
                "kind": "verdict",
            }
        )

    interaction: Interaction = {"plan": draft_plan, "questions": questions}
    return {
        "pending_interaction": interaction,
        "log": [f"ask_followup_poll: prepared {len(questions)} questions"],
    }


def ask_plan_review(
    state: AppState, config: RunnableConfig, store: BaseStore
) -> Command[Literal["create_plan", "__end__"]]:
    """Shows the ready plan with a verdict question. Rejecting it requires a reason.

    Accepted -> END. Rejected -> `create_plan`, which reads the reason as feedback.
    """
    plan = state.get("plan")
    if plan is None:
        raise ValueError("ask_plan_review: no plan in state")
    interaction: Interaction = {
        "plan": plan,
        "questions": [
            {
                "id": VERDICT_ID,
                "text": "Do you accept this plan?",
                "options": [ACCEPT_PLAN, REJECT_PLAN],
                "kind": "verdict",
                "reason_for": [REJECT_PLAN],
            },
        ],
    }
    update = ask_user(interaction, config, store)
    if update.get("emergency_notice"):
        return Command(update=update, goto=END)
    goto: Literal["create_plan", "__end__"] = END if update.get("plan_accepted") else "create_plan"
    update["log"] = [
        f"ask_plan_review: asked to review plan v{plan['version']}",
        *update["log"],
        f"ask_plan_review: -> {goto}",
    ]
    return Command(update=update, goto=goto)


def ask_user(interaction: Interaction, config: RunnableConfig, store: BaseStore) -> AppState:
    """Shows the interaction, waits for answers (the graph's only interrupt) and saves them.

    Resumes with {question_id: answer}:
    - fact question    -> saved as a user fact
    - verdict question -> plan_accepted; an accepted plan is saved to history
    - an option listed in `reason_for` -> its reason, sent under `reason_key(question_id)`,
      is saved as feedback
    Returns a state update for the calling node, which decides where to go next.
    """
    answers: dict[str, str] = interrupt(interaction)
    if reports_emergency("\n".join(answers.values())):
        return stop_for_emergency()

    facts: dict[str, str] = {}
    feedback: list[str] = []
    plan_accepted: bool | None = None
    for question in interaction["questions"]:
        answer = answers.get(question["id"], "").strip()
        kind = question["kind"]
        if kind == "fact":
            if answer:
                facts[question["id"]] = answer
        elif kind == "verdict":
            plan_accepted = answer in _ACCEPTING_ANSWERS
            if answer in question.get("reason_for", []):
                reason = answers.get(reason_key(question["id"]), "").strip()
                if not reason:
                    raise ValueError(f"ask_user: '{answer}' requires a reason")
                feedback.append(reason)
        else:
            assert_never(kind)

    # Saved after interrupt(): the node re-runs from the top on resume.
    user_id = user_id_from(config)
    save_facts(store, user_id, facts)
    for reason in feedback:
        save_feedback(store, user_id, reason)
    plan = interaction["plan"]
    if plan_accepted and plan is not None:
        save_accepted_plan(store, user_id, plan)

    update: AppState = {
        "pending_interaction": None,
        "information_gaps": [],
        "log": [
            f"ask_user: got {len(facts)} facts, {len(feedback)} feedback items, "
            f"verdict={plan_accepted}"
        ],
    }
    if plan_accepted is not None:
        update["plan_accepted"] = plan_accepted
    return update
