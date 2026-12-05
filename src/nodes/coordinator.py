from typing import Literal

from langgraph.graph import END
from langgraph.types import Command, interrupt

from src.state import AppState, PlanDecision

INTERRUPT_TYPE = "plan_decision"


def coordinator(
    state: AppState,
) -> Command[Literal["interviewer", "planner", "__end__"]]:
    """Orchestrates the flow:

    1. no profile yet      -> ask interviewer for a poll
    2. no plan yet         -> ask planner for a plan (planner uses researcher)
    3. plan present        -> ask the user to accept/reject it
       accepted -> end; rejected -> ask interviewer for a rejection-reason poll, then re-plan
    """
    if not state.get("profile"):
        return Command(
            update={
                "poll_purpose": "profile",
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

    # Pauses the graph; resumes with "accepted" or "rejected".
    decision: PlanDecision = interrupt({"type": INTERRUPT_TYPE, "plan": plan})

    if decision == "accepted":
        return Command(
            update={
                "plan_decision": decision,
                "log": [f"coordinator: plan v{plan['version']} accepted"],
            },
            goto=END,
        )
    if decision == "rejected":
        return Command(
            update={
                "plan": None,
                "plan_decision": decision,
                "poll_purpose": "rejection_reason",
                "log": [
                    f"coordinator: plan v{plan['version']} rejected, "
                    "asking interviewer for a rejection-reason poll"
                ],
            },
            goto="interviewer",
        )
    _unreachable: Literal[None] = decision  # exhaustiveness check for type checkers
    return Command(goto=END)
