from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.store.memory import InMemoryStore

from src.agents.coordinator.nodes import orchestrate
from src.agents.interviewer.nodes import (
    ask_initial_poll,
    ask_plan_review,
    ask_followup_poll,
)
from src.agents.planner.nodes import create_plan
from src.agents.researcher.nodes import search_web
from src.state import AppState


def build_graph() -> CompiledStateGraph:
    """Hub-and-spoke graph around `orchestrate`.

    `orchestrate` and `create_plan` pick their next node with `Command(goto=...)`.
    `ask_initial_poll` and `ask_plan_review` interrupt for user input and continue to
    `orchestrate`. `ask_followup_poll` only prepares its questions and continues to
    `create_plan`, which asks them; `search_web` also continues to `create_plan`.

    The checkpointer holds per-thread state and is required for `interrupt()` (waiting
    for user input). The store holds what is known about a user across threads, keyed by `user_id`;
    nodes read and write it directly.
    Both are in memory, so they last for the lifetime of the process.
    """
    builder = StateGraph(AppState)
    builder.add_node("orchestrate", orchestrate)
    builder.add_node("ask_initial_poll", ask_initial_poll)
    builder.add_node("ask_followup_poll", ask_followup_poll)
    builder.add_node("ask_plan_review", ask_plan_review)
    builder.add_node("create_plan", create_plan)
    builder.add_node("search_web", search_web)

    builder.add_edge(START, "orchestrate")
    builder.add_edge("ask_initial_poll", "orchestrate")
    builder.add_edge("ask_plan_review", "orchestrate")
    builder.add_edge("ask_followup_poll", "create_plan")
    builder.add_edge("search_web", "create_plan")
    return builder.compile(checkpointer=InMemorySaver(), store=InMemoryStore())
