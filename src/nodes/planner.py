"""Training planner: a tool-loop agent that searches knowledge and builds plans.

`plan_loop` is a LangGraph tool loop compiled once. The LLM binds `search_knowledge`,
`search_web`, and the JSON schema of `PlannerOutput`. It calls tools through a
`ToolNode` and finishes with `PlannerOutput` JSON. `create_plan` runs the loop and
routes to the next node.
"""

from functools import lru_cache
from typing import Any, Literal

from langchain.agents.structured_output import ProviderStrategy
from langchain_core.messages import SystemMessage
from langchain_core.runnables import RunnableConfig
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from langgraph.store.base import BaseStore
from langgraph.types import Command
from pydantic import BaseModel, Field

from src.config import MAX_GAP_ROUNDS, MODEL_NAME, PLANNER_RECURSION_LIMIT
from src.history import History, load_history, user_id_from
from src.nodes.interviewer import ask_user
from src.nodes.researcher import RESEARCH_TOOLS, search_knowledge, search_web
from src.state import AppState, InformationGap, Plan

PLANNER_SYSTEM_PROMPT = (
    "You are a training planner. "
    "Make a safe, realistic weekly training plan from the user facts and tool results.\n\n"
    "Knowledge search rules:\n"
    "- Always call search_knowledge first to check stored facts before you call search_web.\n"
    "- You can call search_knowledge more than once with focused queries.\n"
    "- Call search_web only if search_knowledge does not give enough information for a safe plan.\n"
    "- Put only source URLs from search_knowledge or search_web into plan.sources.\n\n"
    "Output fields:\n"
    "- plan: the weekly training plan. Omit plan only if you cannot write a rough draft.\n"
    "- missing_user_info: personal details that only the user can give "
    "(injuries, equipment, schedule, preferences). "
    "Do not ask the user for training facts that search_knowledge or search_web can give.\n\n"
    "If you return missing_user_info, the system marks the plan as a draft and calls you again with the answers. "
    "Return a plan with empty missing_user_info only when the plan is final.\n\n"
    "User feedback is in time order. If two feedback items do not agree, use the latest item. "
    "If a previous plan exists, update that plan to apply the feedback. Do not start from zero."
)

FINAL_PLAN_INSTRUCTION = (
    "Do not ask the user more questions. "
    "You must return a final plan now with empty missing_user_info. "
    "State all assumptions in the rationale."
)


class PlanDraft(BaseModel):
    """Part of the plan that the LLM creates."""

    summary: str = Field(description="One-sentence summary of the plan.")
    sessions: list[str] = Field(
        description="One entry for each weekly session, for example 'Mon: easy run, 40 min'."
    )
    rationale: str = Field(
        description="Why this plan fits the user, based on the found knowledge."
    )
    sources: list[str] = Field(
        default_factory=list,
        description="URLs of sources from search_knowledge or search_web that support this plan.",
    )


class GapDraft(BaseModel):
    topic: str = Field(description="Short name of the missing user information.")
    description: str = Field(description="Exact information the user must give and why.")


class PlannerOutput(BaseModel):
    plan: PlanDraft | None = Field(
        default=None,
        description="The plan, or a rough draft while user information is missing.",
    )
    missing_user_info: list[GapDraft] = Field(
        default_factory=list,
        description="Personal information that only the user can give.",
    )


@lru_cache
def _llm() -> Any:
    # Create on first use so module import needs no API key.
    return ChatGoogleGenerativeAI(model=MODEL_NAME).bind_tools(
        RESEARCH_TOOLS, **ProviderStrategy(PlannerOutput).to_model_kwargs()
    )


def _planner_step(state: MessagesState) -> dict[str, Any]:
    return {"messages": [_llm().invoke([SystemMessage(PLANNER_SYSTEM_PROMPT), *state["messages"]])]}


def _build_plan_loop() -> CompiledStateGraph:
    builder = StateGraph(MessagesState)
    builder.add_node("planner", _planner_step)
    builder.add_node("tools", ToolNode(RESEARCH_TOOLS))
    builder.add_edge(START, "planner")
    builder.add_conditional_edges("planner", tools_condition)
    builder.add_edge("tools", "planner")
    return builder.compile()


plan_loop = _build_plan_loop()


def _previous_plan(state: AppState, history: History) -> Plan | None:
    """Return the plan of this thread, or the last accepted plan from the store."""
    plan = state.get("plan")
    if plan is not None:
        return plan
    accepted_plans = history["accepted_plans"]
    return accepted_plans[-1] if accepted_plans else None


def _build_prompt(history: History, previous: Plan | None, final_round: bool) -> str:
    facts = "\n".join(f"- {key}: {value}" for key, value in history["user_facts"].items())
    prompt = f"User facts:\n{facts or '- (none)'}"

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
) -> Command[Literal["ask_followup_poll", "ask_plan_review", "__end__"]]:
    """Build a plan with the tool loop and route to the next node.

    - missing user information -> ask_followup_poll
    - ready plan               -> ask_plan_review
    If a pending follow-up poll exists, ask it first; draft acceptance ends the run.
    After MAX_GAP_ROUNDS, the planner must return a final plan.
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
    previous = _previous_plan(state, history)
    result = plan_loop.invoke(
        {"messages": [("human", _build_prompt(history, previous, final_round))]},
        {**config, "recursion_limit": PLANNER_RECURSION_LIMIT},
    )
    output = PlannerOutput.model_validate_json(result["messages"][-1].text)
    knowledge_calls = sum(
        message.type == "tool" and message.name == search_knowledge.name
        for message in result["messages"]
    )
    web_calls = sum(
        message.type == "tool" and message.name == search_web.name
        for message in result["messages"]
    )

    gaps: list[InformationGap] = (
        []
        if final_round
        else [
            {"topic": gap.topic, "description": gap.description}
            for gap in output.missing_user_info
        ]
    )
    if output.plan is None and not gaps:
        raise RuntimeError("create_plan: LLM returned no plan and no missing user information")

    is_draft = bool(gaps)
    update: AppState = {
        **asked,
        "plan_accepted": None,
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
            "sources": output.plan.sources,
            "is_draft": is_draft,
        }
        update["plan"] = plan
        log = f"create_plan: produced {'draft ' if is_draft else ''}plan v{version}"
    else:
        log = "create_plan: no plan yet"

    goto: Literal["ask_followup_poll", "ask_plan_review"] = (
        "ask_followup_poll" if gaps else "ask_plan_review"
    )
    update["log"] = [
        *asked.get("log", []),
        (
            f"{log} ({knowledge_calls} knowledge searches, {web_calls} web searches), "
            f"{len(gaps)} user gaps -> {goto}"
        ),
    ]
    return Command(update=update, goto=goto)
