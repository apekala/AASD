from typing import Literal

from langgraph.graph import END
from langgraph.types import Command, interrupt

from src.state import AppState, Poll

INTERRUPT_TYPE = "poll"

_POLLS: dict[str, Poll] = {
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


def interviewer(state: AppState) -> Command[Literal["coordinator", "__end__"]]:
    """Creates a poll (hardcoded), hands it to the user and waits for the answers."""
    purpose = state.get("poll_purpose", "profile")
    poll = _POLLS[purpose]

    # Pauses the graph; resumes with the user's answers (question id -> answer).
    answers: dict[str, str] = interrupt({"type": INTERRUPT_TYPE, "poll": poll})

    if purpose == "profile":
        update: AppState = {"poll": poll, "profile": answers}
    elif purpose == "rejection_reason":
        update = {"poll": poll, "rejection_reasons": [answers]}
    else:
        _unreachable: Literal[None] = purpose  # exhaustiveness check for type checkers
        return Command(goto=END)

    update["log"] = [f"interviewer: collected '{purpose}' poll answers {answers}"]
    return Command(update=update, goto="coordinator")
