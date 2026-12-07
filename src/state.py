from operator import add
from typing import Annotated, Literal, TypedDict

PollPurpose = Literal["profile", "rejection_reason"]
# Everything the interviewer can ask the user for: the polls plus the plan review.
InterviewPurpose = Literal["profile", "plan_review", "rejection_reason"]
PlanDecision = Literal["accepted", "rejected"]


class PollQuestion(TypedDict):
    id: str
    text: str
    # Predefined choices; an empty list means a free-text answer.
    options: list[str]


class Poll(TypedDict):
    purpose: PollPurpose
    questions: list[PollQuestion]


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


class AppState(TypedDict, total=False):
    # Set by the coordinator before handing control to the interviewer.
    interview_purpose: InterviewPurpose
    # Latest poll created by the interviewer (kept for inspection/debugging).
    poll: Poll
    # Answers to the "profile" poll: question id -> answer.
    profile: dict[str, str]
    # Answers to "rejection_reason" polls, one entry per rejected plan.
    rejection_reasons: Annotated[list[dict[str, str]], add]
    # Sport knowledge gathered by the researcher.
    knowledge: list[Source]
    plan: Plan | None
    # The user's verdict on the current plan; None until the plan has been reviewed.
    plan_decision: PlanDecision | None
    # Human-readable trace of what each node did.
    log: Annotated[list[str], add]
