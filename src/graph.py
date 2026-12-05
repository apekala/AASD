from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from src.nodes.coordinator import coordinator
from src.nodes.interviewer import interviewer
from src.nodes.planner import planner
from src.nodes.researcher import researcher
from src.state import AppState


def build_graph() -> CompiledStateGraph:
    """Nodes route with `Command(goto=...)`, so only the entry edge is declared here.

    A checkpointer is required for `interrupt()` (waiting for user input).
    """
    builder = StateGraph(AppState)
    builder.add_node("coordinator", coordinator)
    builder.add_node("interviewer", interviewer)
    builder.add_node("planner", planner)
    builder.add_node("researcher", researcher)
    builder.add_edge(START, "coordinator")
    return builder.compile(checkpointer=InMemorySaver())
