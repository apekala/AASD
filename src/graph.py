from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from src.nodes.coordinator import coordinator
from src.nodes.interviewer import interviewer
from src.nodes.knowledge import build_knowledge_subgraph
from src.nodes.planner import planner
from src.state import AppState


def build_graph() -> CompiledStateGraph:
    """Nodes route with `Command(goto=...)`; the only static edges are the entry edge
    and the knowledge subgraph (a plain node with no routing logic) back to the planner.

    A checkpointer is required for `interrupt()` (waiting for user input).
    """
    builder = StateGraph(AppState)
    builder.add_node("coordinator", coordinator)
    builder.add_node("interviewer", interviewer)
    builder.add_node("planner", planner)
    builder.add_node("researcher", build_knowledge_subgraph())
    builder.add_edge(START, "coordinator")
    builder.add_edge("researcher", "planner")
    return builder.compile(checkpointer=InMemorySaver())
