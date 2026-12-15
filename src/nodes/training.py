"""Training analyst: stores reported trainings and checks them against the plan.

`register_training` turns any text (free text from the user, JSON or CSV from an app)
into a `TrainingRecord`. `assess_training` diagnoses it against the accepted plan and the
recent trainings, and continues to `create_plan` when the deviation is serious enough.
"""

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, tool
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.graph import END
from langgraph.store.base import BaseStore
from langgraph.types import Command
from pydantic import BaseModel, Field, field_validator

from src.config import MAX_HISTORY_READS, MODEL_NAME, RECENT_TRAININGS, REPLAN_MIN_SEVERITY
from src.history import (
    get_training,
    load_history,
    recent_trainings,
    save_diagnosis,
    save_feedback,
    save_training,
    user_id_from,
)
from src.state import SEVERITY_ORDER, AppState, Plan, Severity, planning_round_reset
from src.training_models import Metric, TrainingDiagnosis, TrainingRecord

REGISTER_SYSTEM_PROMPT = (
    "You are the training logger of a training assistant. You receive one report of a "
    "training. It may be free text written by the user, or data exported by any app "
    "(JSON, CSV, key-value text) in an unknown format. Describe it as a training record.\n"
    "- performed_at: when the training took place, as an ISO 8601 date or datetime. "
    "Resolve relative dates such as 'yesterday' from the time the report was received. "
    "Leave it empty when the report gives no date.\n"
    "- activity: a short label, e.g. 'running', 'strength', 'yoga', 'rest day'.\n"
    "- summary: two to four sentences with what the report says: what was done, how "
    "long, how hard, how the user felt.\n"
    "- metrics: the measurable values in the report, keyed by a short snake_case name "
    "without the unit; value is a number, or a string when it is not a single number "
    "(e.g. '5x5 @ 80'); unit is empty when there is none.\n"
    "Use only what the report contains. Never invent or estimate values."
)

ASSESS_SYSTEM_PROMPT = (
    "You are the training analyst of a training assistant. A new training was reported. "
    "Judge whether it complies with the user's accepted training plan, using the "
    "user's facts and their recent trainings (newest first, each with its earlier "
    "diagnosis).\n"
    "Finish by calling SubmitDiagnosis with:\n"
    "- severity: none = the training matches the plan; minor = a small, isolated "
    "deviation (e.g. one shorter or skipped session); moderate = a deviation that "
    "makes the plan unrealistic or unsuitable if it continues (e.g. a repeated "
    "pattern of missed sessions); major = a risk or a clear break from the plan (e.g. "
    "an injury, a sharp overload, the plan no longer fits the user).\n"
    "- reason: one or two sentences explaining the diagnosis. Mention the pattern in "
    "the recent trainings when it matters.\n"
    "If the trainings shown are not enough to see a pattern, call read_older_trainings "
    "first; skip it when they are enough.\n"
    "One planned session that the user did differently is not a reason for a high "
    "severity on its own; a rest day or an extra easy session is usually fine."
)

_SEVERITY_RANK = {severity: rank for rank, severity in enumerate(SEVERITY_ORDER)}


class TrainingDraft(BaseModel):
    """The part of the training record the LLM is responsible for."""

    performed_at: datetime | None = Field(
        default=None, description="ISO 8601 date or datetime of the training, if known."
    )
    activity: str = Field(description="Short activity label, e.g. 'running' or 'strength'.")
    summary: str = Field(description="Two to four sentences describing the training.")
    metrics: dict[str, Metric] = Field(
        default_factory=dict,
        description="Measurable values found in the report, keyed by snake_case name.",
    )

    @field_validator("performed_at", mode="before")
    @classmethod
    def _lenient_performed_at(cls, value: Any) -> datetime | None:
        """Missing or unparseable -> None (falls back to received_at); no timezone -> UTC."""
        if not value:
            return None
        try:
            parsed = datetime.fromisoformat(str(value).strip())
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


class SubmitDiagnosis(BaseModel):
    """The final diagnosis of the new training. Call it once you have decided."""

    severity: Severity = Field(description="How serious the deviation from the plan is.")
    reason: str = Field(description="Short explanation of the diagnosis.")


def _register_llm() -> Any:
    return ChatGoogleGenerativeAI(model=MODEL_NAME).with_structured_output(TrainingDraft)


def _older_trainings_tool(
    store: BaseStore,
    user_id: str,
    exclude_id: str,
    shown: list[TrainingRecord],
) -> BaseTool:
    """Tool that reads trainings older than the oldest one in `shown` and appends them."""

    @tool
    def read_older_trainings(count: int) -> str:
        """Reads up to `count` trainings older than the ones already shown, newest first."""
        if not shown:
            return "There are no older trainings."
        older = recent_trainings(
            store,
            user_id,
            max(1, min(count, RECENT_TRAININGS)),
            before=shown[-1].performed_at,
            exclude_id=exclude_id,
        )
        if not older:
            return "There are no older trainings."
        shown.extend(older)
        return "\n".join(_format_training(record) for record in older)

    return read_older_trainings


def register_training(state: AppState, config: RunnableConfig, store: BaseStore) -> AppState:
    """Turns the raw training input into a record and stores it."""
    raw = state.get("training_input")
    received_at = state.get("training_received_at")
    if not raw or not received_at:
        raise ValueError("register_training: state has no training_input or training_received_at")
    source = state.get("training_source", "unknown")

    draft: TrainingDraft = _register_llm().invoke(
        [
            ("system", REGISTER_SYSTEM_PROMPT),
            ("human", f"Received at: {received_at}\n\nTraining report:\n{raw}"),
        ]
    )

    record = TrainingRecord(
        id=str(uuid.uuid4()),
        performed_at=draft.performed_at or received_at,
        performed_at_estimated=draft.performed_at is None,
        received_at=received_at,
        source=source,
        activity=draft.activity,
        summary=draft.summary,
        metrics=draft.metrics,
        raw=raw,
    )
    save_training(store, user_id_from(config), record)
    return {
        "training_input": None,
        "training_id": record.id,
        "log": [
            f"register_training: stored '{record.activity}' training from {source} "
            f"({record.performed_at.isoformat()}, {len(record.metrics)} metrics)"
        ],
    }


def _format_training(record: TrainingRecord) -> str:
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


def _build_assess_prompt(
    facts: dict[str, str],
    plan: Plan,
    training: TrainingRecord,
    shown: list[TrainingRecord],
) -> str:
    facts_text = "\n".join(f"- {key}: {value}" for key, value in facts.items())
    sessions = "\n".join(f"  - {session}" for session in plan["sessions"])
    history = "\n".join(_format_training(record) for record in shown)
    return (
        f"User facts:\n{facts_text or '- (none)'}\n\n"
        f"Accepted plan (v{plan['version']}): {plan['summary']}\n{sessions}\n"
        f"Rationale: {plan['rationale']}\n\n"
        f"New training:\n{_format_training(training)}\n\n"
        f"Recent trainings, newest first:\n{history or '- (none)'}"
    )


def assess_training(
    state: AppState, config: RunnableConfig, store: BaseStore
) -> Command[Literal["create_plan", "__end__"]]:
    """Diagnoses the stored training against the user's last accepted plan.

    - No accepted plan yet -> stored only, END.
    - The LLM sees the RECENT_TRAININGS newest trainings and may call
      `read_older_trainings` up to MAX_HISTORY_READS times before submitting.
    - The diagnosis is saved on the training. From REPLAN_MIN_SEVERITY up it is also
      saved as feedback -> create_plan; otherwise -> END.
    The thread's plan is not used, since it may be an unreviewed draft.
    """
    training_id = state.get("training_id")
    if not training_id:
        raise ValueError("assess_training: state has no training_id")
    user_id = user_id_from(config)

    history = load_history(store, user_id)
    if not history["accepted_plans"]:
        return Command(
            update={"log": ["assess_training: no accepted plan yet, training stored only"]},
            goto=END,
        )
    plan = history["accepted_plans"][-1]

    training = get_training(store, user_id, training_id)
    shown = recent_trainings(store, user_id, RECENT_TRAININGS, exclude_id=training_id)

    read_older = _older_trainings_tool(store, user_id, training_id, shown)
    messages: list[BaseMessage] = [
        SystemMessage(ASSESS_SYSTEM_PROMPT),
        HumanMessage(_build_assess_prompt(history["user_facts"], plan, training, shown)),
    ]
    reads = 0
    while True:
        # The reading tool is withdrawn once the budget is used up, forcing a diagnosis.
        tools = [read_older, SubmitDiagnosis] if reads < MAX_HISTORY_READS else [SubmitDiagnosis]
        response: AIMessage = (
            ChatGoogleGenerativeAI(model=MODEL_NAME)
            .bind_tools(tools, tool_choice="any")
            .invoke(messages)
        )
        messages.append(response)
        if not response.tool_calls:
            raise RuntimeError("assess_training: the LLM made no tool call")
        submitted = next(
            (call for call in response.tool_calls if call["name"] == SubmitDiagnosis.__name__),
            None,
        )
        if submitted is not None:
            output = SubmitDiagnosis(**submitted["args"])
            break
        for call in response.tool_calls:
            messages.append(read_older.invoke(call))
            reads += 1

    diagnosis = TrainingDiagnosis(
        severity=output.severity, reason=output.reason, plan_version=plan["version"]
    )
    save_diagnosis(store, user_id, training_id, diagnosis)
    log = (
        f"assess_training: {output.severity} deviation from plan v{plan['version']} "
        f"({len(shown)} earlier trainings read): {output.reason}"
    )

    if _SEVERITY_RANK[output.severity] < _SEVERITY_RANK[REPLAN_MIN_SEVERITY]:
        return Command(update={"log": [log]}, goto=END)

    save_feedback(store, user_id, f"Training deviation ({output.severity}): {output.reason}")
    return Command(
        update={**planning_round_reset(), "log": [log, "assess_training: planning again"]},
        goto="create_plan",
    )
