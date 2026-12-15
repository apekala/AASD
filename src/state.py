from operator import add
from typing import Annotated, Literal, NotRequired, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages

RunType = Literal["first_run", "follow_up", "automation_update", "register_training"]
QuestionKind = Literal["fact", "verdict"]
Severity = Literal["none", "minor", "moderate", "major"]
# Least to most severe; "none" means the training matches the plan.
SEVERITY_ORDER: tuple[Severity, ...] = ("none", "minor", "moderate", "major")


def reason_key(question_id: str) -> str:
    """Answer key under which a UI sends the reason for a `reason_for` option."""
    return f"{question_id}_reason"


class Source(TypedDict):
    title: str
    url: str
    takeaway: str


class Plan(TypedDict):
    version: int
    summary: str
    sessions: list[str]
    rationale: str
    sources: list[str]
    # True while the planner still has open research requests or user questions.
    is_draft: bool


class Question(TypedDict):
    id: str  # the fact key for kind="fact"
    text: str
    options: list[str]  # empty = free text
    kind: QuestionKind
    # Options that need a free-text reason. When the user picks one, the UI must
    # also send the reason under `reason_key(id)`; it is stored as feedback.
    reason_for: NotRequired[list[str]]


class Interaction(TypedDict):
    plan: Plan | None  # shown above the questions (draft or ready plan)
    questions: list[Question]


class InformationGap(TypedDict):
    """Missing information that only the user can provide."""

    topic: str
    description: str


class AppState(TypedDict, total=False):
    """Working data of the current thread only.

    What the system knows about the user (facts, knowledge, feedback, accepted plans)
    lives in the history store (`src/history.py`), not here.
    """

    run_type: RunType
    # Set by a follow_up run input; `apply_user_update` saves it as feedback and clears it.
    user_update: str | None
    # Set by a register_training run input; `register_training` stores it and clears it.
    training_input: str | None
    training_source: str
    training_received_at: str
    training_id: str | None  # the training just stored, read by assess_training
    # Conversation of assess_training with its read_trainings tool node; cleared per training.
    assessment_messages: Annotated[list[AnyMessage], add_messages]
    plan: Plan | None  # the plan of this thread; None before the first plan
    plan_accepted: bool | None  # None = not reviewed yet
    information_gaps: list[InformationGap]  # latest planner output, read by ask_followup_poll
    research_requests: list[str]  # latest planner output, read by search_web
    pending_interaction: Interaction | None  # follow-up poll, asked by create_plan
    gap_rounds: int  # incremented whenever the planner asks for research or user info
    # Human-readable trace of what each node did.
    log: Annotated[list[str], add]


def planning_round_reset() -> AppState:
    """State update that starts a fresh planning round; history and the thread's plan stay."""
    return {
        "plan_accepted": None,
        "gap_rounds": 0,
        "information_gaps": [],
        "research_requests": [],
    }
