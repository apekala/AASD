"""Training assessor: an LLM that may read older trainings before it diagnoses a new one.

`assess_loop` is a small LangGraph tool loop, built once. The LLM is bound to its tools
and to the JSON schema of `Diagnosis`, so it either calls `read_older_trainings` (the
`ToolNode` runs it and the LLM is asked again) or it answers with the diagnosis as JSON
and the loop ends. `assess_training` (`training.py`) runs it and acts on the result.
"""

from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

from langchain.agents.structured_output import ProviderStrategy
from langchain.tools import ToolRuntime, tool
from langchain_core.messages import SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from pydantic import BaseModel, Field

from src.config import MODEL_NAME, RECENT_TRAININGS
from src.history import recent_trainings, user_id_from
from src.state import Severity
from src.training_models import TrainingRecord

ASSESS_SYSTEM_PROMPT = (
    "You are the training analyst of a training assistant. A new training was reported. "
    "Judge whether it complies with the user's accepted training plan, using the "
    "user's facts and their recent trainings (newest first, each with its earlier "
    "diagnosis).\n"
    "When you have enough evidence, answer with your diagnosis:\n"
    "- severity: none = the training matches the plan; minor = a small, isolated "
    "deviation (e.g. one shorter or skipped session); moderate = a deviation that "
    "makes the plan unrealistic or unsuitable if it continues (e.g. a repeated "
    "pattern of missed sessions); major = a risk or a clear break from the plan (e.g. "
    "an injury, a sharp overload, the plan no longer fits the user).\n"
    "- reason: one or two sentences explaining the diagnosis. Mention the pattern in "
    "the recent trainings when it matters.\n"
    "If the trainings shown are not enough to see a pattern, call read_older_trainings "
    "first; you may call it several times at once (e.g. for different periods). "
    "Skip it when they are enough.\n"
    "One planned session that the user did differently is not a reason for a high "
    "severity on its own; a rest day or an extra easy session is usually fine."
)


class Diagnosis(BaseModel):
    """The final diagnosis of the new training."""

    severity: Severity = Field(description="How serious the deviation from the plan is.")
    reason: str = Field(description="Short explanation of the diagnosis.")


class AssessState(MessagesState):
    training_id: str  # the training being assessed; its record is not offered to the tool


def format_training(record: TrainingRecord) -> str:
    date = record.performed_at.isoformat()
    if record.performed_at_estimated:
        date += " (date estimated)"
    line = f"- {date} [{record.activity}] {record.summary}"
    if record.metrics:
        metrics = ", ".join(
            f"{name}={metric.value}{' ' + metric.unit if metric.unit else ''}"
            for name, metric in record.metrics.items()
        )
        line += f"\n  metrics: {metrics}"
    if record.diagnosis is not None:
        line += f"\n  diagnosis: {record.diagnosis.severity} - {record.diagnosis.reason}"
    return line


@tool
def read_older_trainings(before: str, count: int, runtime: ToolRuntime) -> str:
    """Reads up to `count` trainings performed before `before`, newest first.

    `before` is an ISO 8601 datetime, normally the date of the oldest training you have seen.
    """
    try:
        cutoff = datetime.fromisoformat(before.strip())
    except ValueError:
        return f"'{before}' is not an ISO 8601 datetime."
    if cutoff.tzinfo is None:
        cutoff = cutoff.replace(tzinfo=UTC)
    assert runtime.store is not None
    older = recent_trainings(
        runtime.store,
        user_id_from(runtime.config),
        max(1, min(count, RECENT_TRAININGS)),
        before=cutoff,
        exclude_id=runtime.state["training_id"],
    )
    if not older:
        return "There are no older trainings."
    return "\n".join(format_training(record) for record in older)


_TOOLS = [read_older_trainings]


@lru_cache
def _llm() -> Any:
    # Created on first use, so importing this module needs no API key.
    return ChatGoogleGenerativeAI(model=MODEL_NAME).bind_tools(
        _TOOLS, **ProviderStrategy(Diagnosis).to_model_kwargs()
    )


def assessor(state: AssessState) -> dict[str, Any]:
    return {"messages": [_llm().invoke([SystemMessage(ASSESS_SYSTEM_PROMPT), *state["messages"]])]}


def _build() -> CompiledStateGraph:
    builder = StateGraph(AssessState)
    builder.add_node("assessor", assessor)
    builder.add_node("tools", ToolNode(_TOOLS))
    builder.add_edge(START, "assessor")
    builder.add_conditional_edges("assessor", tools_condition)  # tool calls -> "tools", else END
    builder.add_edge("tools", "assessor")
    return builder.compile()


assess_loop = _build()


def parse_diagnosis(result: dict[str, Any]) -> Diagnosis:
    """The diagnosis is the JSON text of the last message of a finished loop."""
    return Diagnosis.model_validate_json(result["messages"][-1].text)
