from typing import Any, Literal

from langchain_core.runnables import RunnableConfig
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.store.base import BaseStore
from langgraph.types import Command
from pydantic import BaseModel, Field

from src.agents.interviewer.nodes import ask_user
from src.agents.planner.prompts import FINAL_PLAN_INSTRUCTION, PLANNER_SYSTEM_PROMPT
from src.config import MAX_GAP_ROUNDS, MODEL_NAME
from src.history import History, load_history, user_id_from
from src.state import AppState, InformationGap, Plan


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


def create_plan(
    state: AppState, config: RunnableConfig, store: BaseStore
) -> Command[Literal["search_web", "ask_followup_poll", "orchestrate"]]:
    """Builds a plan and/or asks for more information, then routes itself.

    research requests -> search_web, missing user info -> ask_followup_poll,
    ready plan -> orchestrate. Once MAX_GAP_ROUNDS is reached the planner must deliver a
    final plan and any requests or gaps are dropped, which bounds the loops.
    A pending follow-up poll is asked first; if the user accepts the draft there, it
    hands over to orchestrate instead of planning again.
    """
    asked: AppState = {}
    interaction = state.get("pending_interaction")
    if interaction is not None:
        asked = ask_user(interaction, config, store)
        if asked.get("plan_accepted"):
            asked["log"] = [*asked["log"], "create_plan: draft accepted -> orchestrate"]
            return Command(update=asked, goto="orchestrate")

    gap_rounds = state.get("gap_rounds", 0)
    final_round = gap_rounds >= MAX_GAP_ROUNDS

    history = load_history(store, user_id_from(config))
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
        "needs_planning": False,
        "plan_accepted": None,
        "research_requests": requests,
        "information_gaps": gaps,
        "gap_rounds": gap_rounds + 1 if is_draft else gap_rounds,
    }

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
        goto: Literal["search_web", "ask_followup_poll", "orchestrate"] = "search_web"
    elif gaps:
        goto = "ask_followup_poll"
    else:
        goto = "orchestrate"
    update["log"] = [
        *asked.get("log", []),
        f"{log}, {len(requests)} research requests, {len(gaps)} user gaps -> {goto}",
    ]
    return Command(update=update, goto=goto)
