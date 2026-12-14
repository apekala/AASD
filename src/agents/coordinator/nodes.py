from typing import Literal, assert_never

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END
from langgraph.store.base import BaseStore
from langgraph.types import Command

from src.history import load_history, save_feedback, user_id_from
from src.state import AppState


def orchestrate(
    state: AppState, config: RunnableConfig, store: BaseStore
) -> Command[
    Literal["ask_initial_poll", "create_plan", "ask_plan_review", "__end__"]
]:
    """Hub of the graph. Rule-based (no LLM): looks at the state and picks the next node.

    1. automation_update            -> not implemented
    2. first_run, no known facts    -> ask_initial_poll
       follow_up, no known facts    -> error (the user must be known already)
       ("known" = saved in the history store, which can outlive the thread)
    3. pending user update          -> save it as feedback, reset the planning round
                                       -> create_plan
    4. plan accepted                -> END
    5. needs_planning               -> create_plan
    6. ready plan, not reviewed     -> ask_plan_review
    7. anything else                -> error (inconsistent state, would loop forever)
    """
    run_type = state.get("run_type")
    user_id = user_id_from(config)
    has_facts = bool(load_history(store, user_id)["user_facts"])

    if run_type is None:
        raise ValueError("orchestrate: state has no run_type")
    if run_type == "automation_update":
        raise NotImplementedError("orchestrate: automation_update runs are not implemented")
    if run_type == "first_run":
        if not has_facts:
            return Command(
                update={"log": ["orchestrate: unknown user, asking the initial poll"]},
                goto="ask_initial_poll",
            )
    elif run_type == "follow_up":
        if not has_facts:
            raise ValueError("orchestrate: follow_up run for a user without any known facts")
    else:
        assert_never(run_type)

    user_update = state.get("user_update")
    if user_update:
        save_feedback(store, user_id, user_update)
        # Everything else (history in the store, the plan of this thread) stays as is.
        return Command(
            update={
                "user_update": None,
                "needs_planning": True,
                "plan_accepted": None,
                "gap_rounds": 0,
                "information_gaps": [],
                "research_requests": [],
                "log": ["orchestrate: user update received, planning again"],
            },
            goto="create_plan",
        )

    if state.get("plan_accepted"):
        return Command(update={"log": ["orchestrate: plan accepted, done"]}, goto=END)

    if state.get("needs_planning"):
        return Command(update={"log": ["orchestrate: planning needed"]}, goto="create_plan")

    plan = state.get("plan")
    if plan is not None and not plan["is_draft"] and state.get("plan_accepted") is None:
        return Command(
            update={"log": [f"orchestrate: plan v{plan['version']} ready, asking for review"]},
            goto="ask_plan_review",
        )

    raise RuntimeError(
        "orchestrate: inconsistent state, no rule applies "
        f"(plan={'set' if plan is not None else 'none'}, "
        f"plan_accepted={state.get('plan_accepted')}, "
        f"needs_planning={state.get('needs_planning')})"
    )
