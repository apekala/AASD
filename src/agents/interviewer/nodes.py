"""Interviewer: everything that talks to the user.

The poll builders prepare a `pending_interaction`; `ask_user` is the only node that
calls `interrupt()` and turns the answers into state updates.
"""

from typing import Any, assert_never

from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.runnables import RunnableConfig
from langgraph.store.base import BaseStore
from langgraph.types import interrupt
from pydantic import BaseModel, Field

from src.agents.interviewer.prompts import FOLLOWUP_QUESTIONS_PROMPT
from src.config import MODEL_NAME
from src.history import (
    load_history,
    save_accepted_plan,
    save_facts,
    save_feedback,
    user_id_from,
)
from src.state import AppState, Interaction, Question, reason_key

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


def prepare_initial_poll(state: AppState) -> AppState:
    """Puts the preset poll that gets to know a new user into pending_interaction."""
    interaction: Interaction = {"plan": None, "questions": list(_INITIAL_POLL)}
    return {
        "pending_interaction": interaction,
        "log": ["prepare_initial_poll: prepared the initial poll"],
    }


def generate_followup_poll(
    state: AppState, config: RunnableConfig, store: BaseStore
) -> AppState:
    """Turns the planner's information gaps into questions, shown with the draft plan."""
    gaps = state.get("information_gaps") or []
    if not gaps:
        raise ValueError("generate_followup_poll: no information_gaps in state")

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
        "log": [f"generate_followup_poll: asking {len(questions)} questions"],
    }


def prepare_plan_review(state: AppState) -> AppState:
    """Attaches the ready plan to a verdict question. Rejecting it requires a reason."""
    plan = state.get("plan")
    if plan is None:
        raise ValueError("prepare_plan_review: no plan in state")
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
    return {
        "pending_interaction": interaction,
        "log": [f"prepare_plan_review: prepared review of plan v{plan['version']}"],
    }


def ask_user(state: AppState, config: RunnableConfig, store: BaseStore) -> AppState:
    """The only interrupt in the graph: shows pending_interaction and stores the answers.

    Resumes with {question_id: answer}. Answers are mapped by question kind:
    fact -> saved as a user fact, verdict -> plan_accepted.
    If the chosen option is listed in the question's `reason_for`, the answers must
    also hold the reason under `reason_key(question_id)`; it is saved as feedback.
    Facts, feedback and accepted plans go to the user's history in the store.
    Unless the plan was accepted, planning is needed again afterwards.
    """
    interaction = state.get("pending_interaction")
    if interaction is None:
        raise ValueError("ask_user: no pending_interaction in state")

    answers: dict[str, str] = interrupt(interaction)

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
    plan = state.get("plan")
    if plan_accepted and plan is not None:
        save_accepted_plan(store, user_id, plan)

    update: AppState = {
        "pending_interaction": None,
        "information_gaps": [],
        "needs_planning": not plan_accepted,
        "log": [
            f"ask_user: got {len(facts)} facts, {len(feedback)} feedback items, "
            f"verdict={plan_accepted}"
        ],
    }
    if plan_accepted is not None:
        update["plan_accepted"] = plan_accepted
    return update
