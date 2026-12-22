from typing import Any, Literal

from langchain_core.runnables import RunnableConfig
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.graph import END
from langgraph.store.base import BaseStore
from langgraph.types import Command
from pydantic import BaseModel, Field

from src.config import MAX_GAP_ROUNDS, MODEL_NAME
from src.history import History, load_history, load_knowledge, user_id_from
from src.nodes.interviewer import ask_user
from src.state import AppState, InformationGap, Plan

PLANNER_SYSTEM_PROMPT = (
    "You are a training planner. Create a safe, realistic weekly training plan for the "
    "user, based strictly on the provided user facts and knowledge.\n\n"
    "You may return up to three kinds of output:\n"
    "- plan: the weekly plan. Omit it only if you cannot write even a rough draft.\n"
    "- research_requests: topics to look up on the web. Request research when the "
    "provided knowledge is insufficient to build a safe, well-founded plan.\n"
    "- missing_user_info: personal information only the user can provide (injuries, "
    "equipment, schedule, preferences). Never ask the user for something web research "
    "can answer.\n"
    "If you return research requests or missing user info, the plan is treated as a "
    "draft and you will be called again with the results. Return a plan with no "
    "requests and no missing info only when it is final.\n\n"
    "Feedback items are listed in chronological order; when they conflict, the latest "
    "one wins. If a previous plan is given, adjust it to address the feedback instead "
    "of starting over."
)

FINAL_PLAN_INSTRUCTION = (
    "No more research or questions are allowed. You MUST return a final plan now, with "
    "empty research_requests and empty missing_user_info. State any assumptions in the "
    "rationale."
)


class PlanDraft(BaseModel):
    """The part of the plan the LLM is responsible for."""

    summary: str = Field(description="One-sentence overview of the plan.")
    sessions: list[str] = Field(
        description="One entry per weekly session, e.g. 'Mon: easy run, 40 min'."
    )
    rationale: str = Field(
        description="Why this plan fits the user, grounded in the provided knowledge."
    )


class GapDraft(BaseModel):
    topic: str = Field(description="Short name of the missing information.")
    description: str = Field(description="What exactly the user should tell us and why.")


class PlannerOutput(BaseModel):
    plan: PlanDraft | None = Field(
        default=None, description="The plan, or a rough draft while information is missing."
    )
    research_requests: list[str] = Field(
        default_factory=list,
        description="Topics to research on the web because the knowledge is insufficient.",
    )
    missing_user_info: list[GapDraft] = Field(
        default_factory=list,
        description="Personal information only the user can provide.",
    )


def _planner_llm() -> Any:
    return ChatGoogleGenerativeAI(model=MODEL_NAME).with_structured_output(PlannerOutput)


def _previous_plan(state: AppState, history: History) -> Plan | None:
    """The plan of this thread, or else the user's last accepted plan from the store."""
    plan = state.get("plan")
    if plan is not None:
        return plan
    accepted_plans = history["accepted_plans"]
    return accepted_plans[-1] if accepted_plans else None


def _build_prompt(history: History, previous: Plan | None, final_round: bool) -> str:
    facts = "\n".join(f"- {key}: {value}" for key, value in history["user_facts"].items())
    knowledge = "\n".join(
        f"- {source['title']} ({source['url']}): {source['takeaway']}"
        for source in history["knowledge"]
    )
    prompt = f"User facts:\n{facts or '- (none)'}\n\nKnowledge:\n{knowledge or '- (none yet)'}"

    feedback = history["feedback"]
    if feedback:
        numbered = "\n".join(f"{index}. {item}" for index, item in enumerate(feedback, start=1))
        prompt += f"\n\nFeedback from the user, oldest first:\n{numbered}"

    if previous is not None:
        sessions = "\n".join(f"  - {session}" for session in previous["sessions"])
        prompt += (
            f"\n\nPrevious plan (v{previous['version']}): {previous['summary']}\n"
            f"{sessions}\nRationale: {previous['rationale']}"
        )

    if final_round:
        prompt += f"\n\n{FINAL_PLAN_INSTRUCTION}"
    return prompt


def _knowledge_query(history: History) -> str:
    facts = "\n".join(f"{key}: {value}" for key, value in history["user_facts"].items())
    recent_feedback = "\n".join(history["feedback"][-3:])
    return "\n".join(part for part in (facts, recent_feedback) if part).strip()


def create_plan(
    state: AppState, config: RunnableConfig, store: BaseStore
) -> Command[Literal["search_web", "ask_followup_poll", "ask_plan_review", "__end__"]]:
    """Builds a plan or asks for what is missing, then routes itself.

    - research requests -> search_web
    - missing user info -> ask_followup_poll
    - ready plan        -> ask_plan_review
    A pending follow-up poll is asked first; accepting the draft there ends the run.
    After MAX_GAP_ROUNDS the planner must return a final plan, which bounds the loops.
    """
    asked: AppState = {}
    interaction = state.get("pending_interaction")
    if interaction is not None:
        asked = ask_user(interaction, config, store)
        if asked.get("plan_accepted"):
            asked["log"] = [*asked["log"], "create_plan: draft accepted -> END"]
            return Command(update=asked, goto=END)

    gap_rounds = state.get("gap_rounds", 0)
    final_round = gap_rounds >= MAX_GAP_ROUNDS

    history = load_history(store, user_id_from(config))
    knowledge_query = state.get("knowledge_query") or _knowledge_query(history)
    history["knowledge"] = load_knowledge(store, knowledge_query)
    previous = _previous_plan(state, history)
    output: PlannerOutput = _planner_llm().invoke(
        [
            ("system", PLANNER_SYSTEM_PROMPT),
            ("human", _build_prompt(history, previous, final_round)),
        ]
    )

    requests = [] if final_round else output.research_requests
    gaps: list[InformationGap] = (
        []
        if final_round
        else [{"topic": gap.topic, "description": gap.description} for gap in output.missing_user_info]
    )
    if output.plan is None and not requests and not gaps:
        raise RuntimeError("create_plan: the LLM returned no plan and nothing to research or ask")

    is_draft = bool(requests or gaps)
    update: AppState = {
        **asked,
        "plan_accepted": None,
        "research_requests": requests,
        "information_gaps": gaps,
        "gap_rounds": gap_rounds + 1 if is_draft else gap_rounds,
    }
    if requests:
        update["knowledge_query"] = "\n".join(requests)
    elif knowledge_query:
        update["knowledge_query"] = knowledge_query

    if output.plan is not None:
        version = (previous["version"] if previous is not None else 0) + 1
        plan: Plan = {
            "version": version,
            "summary": output.plan.summary,
            "sessions": output.plan.sessions,
            "rationale": output.plan.rationale,
            "sources": [source["url"] for source in history["knowledge"]],
            "is_draft": is_draft,
        }
        update["plan"] = plan
        log = f"create_plan: produced {'draft ' if is_draft else ''}plan v{version}"
    else:
        log = "create_plan: no plan yet"

    if requests:
        goto: Literal["search_web", "ask_followup_poll", "ask_plan_review"] = "search_web"
    elif gaps:
        goto = "ask_followup_poll"
    else:
        goto = "ask_plan_review"
    update["log"] = [
        *asked.get("log", []),
        f"{log}, {len(requests)} research requests, {len(gaps)} user gaps -> {goto}",
    ]
    return Command(update=update, goto=goto)