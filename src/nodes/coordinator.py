from typing import Literal, assert_never

from langchain_core.runnables import RunnableConfig
from langgraph.store.base import BaseStore

from src.history import load_history, save_feedback, user_id_from
from src.safety import reports_emergency
from src.state import AppState, planning_round_reset


def route_run(
    state: AppState,
) -> Literal["ask_initial_poll", "apply_user_update", "register_training", "stop_for_emergency"]:
    """Picks the entry node by run type. Used as the conditional edge on START, not a node."""
    run_type = state.get("run_type")
    if run_type is None:
        raise ValueError("route_run: state has no run_type")
    if run_type == "first_run":
        return "ask_initial_poll"
    if run_type == "follow_up":
        if reports_emergency(state.get("user_update") or ""):
            return "stop_for_emergency"
        return "apply_user_update"
    if run_type == "register_training":
        if reports_emergency(state.get("training_input") or ""):
            return "stop_for_emergency"
        return "register_training"
    if run_type == "automation_update":
        raise NotImplementedError("route_run: automation_update runs are not implemented")
    assert_never(run_type)


def apply_user_update(state: AppState, config: RunnableConfig, store: BaseStore) -> AppState:
    """Saves the follow-up update as feedback and starts a new planning round (-> create_plan)."""
    user_update = state.get("user_update")
    if not user_update:
        raise ValueError("apply_user_update: state has no user_update")
    user_id = user_id_from(config)
    if not load_history(store, user_id)["user_facts"]:
        raise ValueError("apply_user_update: follow_up run for a user without any known facts")

    save_feedback(store, user_id, user_update)
    return {
        **planning_round_reset(),
        "user_update": None,
        "log": ["apply_user_update: user update saved as feedback, planning again"],
    }
