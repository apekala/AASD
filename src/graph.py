from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.store.memory import InMemoryStore

from src.agents.coordinator.nodes import route
from src.agents.interviewer.nodes import (
    ask_user,
    generate_followup_poll,
    prepare_initial_poll,
    prepare_plan_review,
)
from src.agents.planner.nodes import create_plan
from src.agents.researcher.nodes import search_web
from src.state import AppState


def build_graph() -> CompiledStateGraph:
    """Hub-and-spoke graph around `route`.

    `route` and `create_plan` pick their next node with `Command(goto=...)`. The
    poll builders always continue to `ask_user`, `ask_user` continues to `route`, and
    `search_web` continues to `create_plan`.

    The checkpointer holds per-thread state and is required for `interrupt()` (waiting
    for user input). The store holds what is known about a user across threads, keyed by `user_id`;
    nodes read and write it directly.
    Both are in memory, so they last for the lifetime of the process.
    """
    builder = StateGraph(AppState)
    builder.add_node("route", route)
    builder.add_node("prepare_initial_poll", prepare_initial_poll)
    builder.add_node("generate_followup_poll", generate_followup_poll)
    builder.add_node("prepare_plan_review", prepare_plan_review)
    builder.add_node("ask_user", ask_user)
    builder.add_node("create_plan", create_plan)
    builder.add_node("search_web", search_web)

    builder.add_edge(START, "route")
    builder.add_edge("prepare_initial_poll", "ask_user")
    builder.add_edge("generate_followup_poll", "ask_user")
    builder.add_edge("prepare_plan_review", "ask_user")
    builder.add_edge("ask_user", "route")
    builder.add_edge("search_web", "create_plan")
    return builder.compile(checkpointer=InMemorySaver(), store=InMemoryStore())
