from typing import Literal, assert_never

from langgraph.graph import END
from langgraph.types import Command

from src.state import AppState


def coordinator(
    state: AppState,
) -> Command[Literal["interviewer", "planner", "__end__"]]:
    """Orchestrates the flow. All user interaction is delegated to the interviewer.

    1. no profile yet      -> interviewer: profile poll
    2. no plan yet         -> planner (which uses the researcher)
    3. plan not reviewed   -> interviewer: plan review
    4. plan accepted       -> end
       plan rejected       -> interviewer: rejection-reason poll, then re-plan
    """
    if not state.get("profile"):
        return Command(
            update={
                "interview_purpose": "profile",
                "log": ["coordinator: asking interviewer for a profile poll"],
            },
            goto="interviewer",
        )

    plan = state.get("plan")
    if plan is None:
        return Command(
            update={"log": ["coordinator: asking planner for a plan"]},
            goto="planner",
        )

    decision = state.get("plan_decision")
    if decision is None:
        return Command(
            update={
                "interview_purpose": "plan_review",
                "log": [f"coordinator: asking interviewer to review plan v{plan['version']}"],
            },
            goto="interviewer",
        )
    if decision == "accepted":
        return Command(
            update={"log": [f"coordinator: plan v{plan['version']} accepted"]},
            goto=END,
        )
    if decision == "rejected":
        return Command(
            update={
                # Clearing both makes the next pass go through the planner and a new review.
                "plan": None,
                "plan_decision": None,
                "interview_purpose": "rejection_reason",
                "log": [
                    f"coordinator: plan v{plan['version']} rejected, "
                    "asking interviewer for a rejection-reason poll"
                ],
            },
            goto="interviewer",
        )
    assert_never(decision)
