"""Inputs that start a graph run, one builder per run type.

What the system knows about the user (facts, knowledge, feedback, accepted plans)
lives in the history store, so a follow-up run works on any thread of the same user.
"""

from datetime import UTC, datetime

from src.state import AppState


def first_run_input() -> AppState:
    """Starts with the initial poll; for a known user it updates their facts."""
    return {"run_type": "first_run"}


def follow_up_input(
    # TEMPORARY: a single free-text description of a goal or constraint change.
    # To be replaced by a richer update schema later.
    update: str,
) -> AppState:
    """A known user reports a change in goals or constraints; planning starts again."""
    return {"run_type": "follow_up", "user_update": update}


def register_training_input(raw: str, source: str = "user_ui") -> AppState:
    """A training reported by the user or an app; the graph stores and assesses it.

    `raw` is any text (free text, JSON, CSV...). `source` is a free label, e.g. "strava_webhook".
    """
    return {
        "run_type": "register_training",
        "training_input": raw,
        "training_source": source,
        "training_received_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def automation_update_input() -> AppState:
    raise NotImplementedError("automation_update runs are not implemented yet")
