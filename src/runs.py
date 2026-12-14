"""Inputs that start a graph run, one builder per run type.

What the system knows about the user (facts, knowledge, feedback, accepted plans)
lives in the history store, so a follow-up run works on any thread of the same user.
"""

from src.state import AppState


def first_run_input() -> AppState:
    """A new, unknown user: the graph starts with the initial poll."""
    return {"run_type": "first_run"}


def follow_up_input(
    # TEMPORARY: a single free-text description of a goal or constraint change.
    # To be replaced by a richer update schema later.
    update: str,
) -> AppState:
    """A later interaction by a user the system already knows (same thread).

    Carries only the update; `orchestrate` resets whatever the new planning round needs.
    """
    return {"run_type": "follow_up", "user_update": update}


def automation_update_input() -> AppState:
    raise NotImplementedError("automation_update runs are not implemented yet")
