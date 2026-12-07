from typing import Literal, assert_never

from langgraph.types import Command, interrupt

from src.state import AppState, PlanDecision, Poll, PollPurpose

POLL = "poll"
PLAN_REVIEW = "plan_review"

_POLLS: dict[PollPurpose, Poll] = {
    "profile": {
        "purpose": "profile",
        "questions": [
            {
                "id": "sport",
                "text": "Which sport do you want to train for?",
                "options": [],
            },
            {
                "id": "level",
                "text": "What is your current level?",
                "options": ["Beginner", "Intermediate", "Advanced"],
            },
            {
                "id": "days_per_week",
                "text": "How many days per week can you train?",
                "options": [],
            },
            {
                "id": "goal",
                "text": "What is your main goal?",
                "options": [],
            },
        ],
    },
    "rejection_reason": {
        "purpose": "rejection_reason",
        "questions": [
            {
                "id": "reason",
                "text": "Why did you reject the plan?",
                "options": [],
            },
        ],
    },
}


def interviewer(state: AppState) -> Command[Literal["coordinator"]]:
    """The only node that talks to the user. Pauses the graph until the user responds.

    - profile / rejection_reason: hands the user a (hardcoded) poll, stores the answers
    - plan_review: shows the user the plan, stores their accept/reject decision
    """
    purpose = state.get("interview_purpose", "profile")

    if purpose == "profile":
        poll = _POLLS[purpose]
        # Resumes with the user's answers (question id -> answer).
        answers: dict[str, str] = interrupt({"type": POLL, "poll": poll})
        update: AppState = {
            "poll": poll,
            "profile": answers,
            "log": [f"interviewer: collected profile poll answers {answers}"],
        }
    elif purpose == "rejection_reason":
        poll = _POLLS[purpose]
        answers = interrupt({"type": POLL, "poll": poll})
        update = {
            "poll": poll,
            "rejection_reasons": [answers],
            "log": [f"interviewer: collected rejection reason {answers}"],
        }
    elif purpose == "plan_review":
        # Resumes with "accepted" or "rejected".
        decision: PlanDecision = interrupt({"type": PLAN_REVIEW, "plan": state["plan"]})
        update = {
            "plan_decision": decision,
            "log": [f"interviewer: user {decision} the plan"],
        }
    else:
        assert_never(purpose)

    return Command(update=update, goto="coordinator")
