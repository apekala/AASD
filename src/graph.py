from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.store.base import IndexConfig
from langgraph.store.memory import InMemoryStore
from src.embeddings import embed_texts

from src.nodes.coordinator import apply_user_update, route_run
from src.nodes.interviewer import ask_followup_poll, ask_initial_poll, ask_plan_review
from src.nodes.planner import create_plan
from src.nodes.researcher import search_web
from src.nodes.training import assess_training, register_training
from src.state import AppState


def _builder() -> StateGraph:
    """Wires the nodes. `route_run` picks the entry node; after that each node routes itself.

    Flow:
        first_run          -> ask_initial_poll  -> create_plan
        follow_up          -> apply_user_update -> create_plan
        register_training  -> register_training -> assess_training -> END | create_plan
        create_plan        -> search_web | ask_followup_poll (both return to create_plan)
                              | ask_plan_review | END (draft accepted)
        ask_plan_review    -> END (accepted) | create_plan (rejected)

    Single-exit nodes use the fixed edges below; the others return `Command(goto=...)`.
    """
    builder = StateGraph(AppState)
    builder.add_node("ask_initial_poll", ask_initial_poll)
    builder.add_node("apply_user_update", apply_user_update)
    builder.add_node("ask_followup_poll", ask_followup_poll)
    builder.add_node("ask_plan_review", ask_plan_review)
    builder.add_node("create_plan", create_plan)
    builder.add_node("search_web", search_web)
    builder.add_node("register_training", register_training)
    builder.add_node("assess_training", assess_training)
    builder.add_conditional_edges(START, route_run)
    builder.add_edge("ask_initial_poll", "create_plan")
    builder.add_edge("apply_user_update", "create_plan")
    builder.add_edge("ask_followup_poll", "create_plan")
    builder.add_edge("search_web", "create_plan")
    builder.add_edge("register_training", "assess_training")
    return builder


def build_graph() -> CompiledStateGraph:
    """Graph for the CLI. The checkpointer is required for `interrupt()`.

    The checkpointer keeps each thread's state. The store keeps each user's history
    across threads. Both live in memory only, in this process.
    """
    index: IndexConfig = {
        "embed": embed_texts,
        "dims": 768,
        "fields": ["title", "takeaway", "topic", "sport"],
    }
    store = InMemoryStore(index=index)
    return _builder().compile(checkpointer=InMemorySaver(), store=store)


# LangGraph API (`langgraph dev`) rejects a graph that brings its own checkpointer
# or store. The server attaches both. `langgraph.json` points at this object.
graph = _builder().compile()
