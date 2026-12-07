"""Knowledge subgraph: gathers sport knowledge from two independent sources.
Both nodes run in parallel and append to `knowledge` (a reducer merges the two
lists). The subgraph has its own state schema; it shares `profile`, `knowledge`
and `log` with the parent graph, so it is added to the parent as a plain node.
"""

from operator import add
from typing import Annotated, Any, TypedDict

from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from src.config import MODEL_NAME
from src.state import Source

MAX_WEB_SOURCES = 4


class KnowledgeState(TypedDict, total=False):
    # Read from the parent graph.
    profile: dict[str, str]
    # Written by both search nodes; the reducer concatenates their results.
    knowledge: Annotated[list[Source], add]
    log: Annotated[list[str], add]


def search_memory_node(state: KnowledgeState) -> dict[str, Any]:
    """Looks up knowledge already stored in memory (hardcoded for now)."""
    sport = state["profile"]["sport"]
    knowledge: list[Source] = [
        {
            "title": f"Periodization basics for {sport.lower()}",
            "url": "https://example.org/periodization",
            "takeaway": "Alternate load and recovery weeks; raise volume by ~10% per week.",
        },
        {
            "title": f"Injury prevention in {sport.lower()}",
            "url": "https://example.org/injury-prevention",
            "takeaway": "Keep ~80% of sessions at low intensity; include rest days.",
        },
    ]
    return {
        "knowledge": knowledge,
        "log": [f"search_memory: found {len(knowledge)} sources for '{sport}'"],
    }


def _web_llm() -> Any:
    """Gemini with the built-in Google Search grounding tool (AI Studio)."""
    return ChatGoogleGenerativeAI(model=MODEL_NAME)


def _build_query(profile: dict[str, str]) -> str:
    details = "\n".join(f"- {key}: {value}" for key, value in profile.items())
    return (
        "Search the web for evidence-based training guidance (periodization, load "
        "progression, recovery, injury prevention) for this athlete and summarize "
        f"the key findings.\n\nAthlete profile:\n{details}"
    )


def _sources_from_grounding(grounding: dict[str, Any]) -> list[Source]:
    """Turns Gemini grounding metadata into sources.

    Each grounding chunk is a web page; each grounding support links a sentence of
    the answer to the chunk(s) it came from. A source's takeaway is the answer text
    that cites it. Chunks nobody cited are dropped.
    """
    chunks = grounding.get("grounding_chunks") or []
    takeaways: dict[int, list[str]] = {}
    for support in grounding.get("grounding_supports") or []:
        text = (support.get("segment") or {}).get("text")
        if not text:
            continue
        for index in support.get("grounding_chunk_indices") or []:
            takeaways.setdefault(index, []).append(text)

    sources: list[Source] = []
    seen_urls: set[str] = set()
    for index, chunk in enumerate(chunks):
        web = chunk.get("web") or {}
        url = web.get("uri")
        if not url or url in seen_urls or index not in takeaways:
            continue
        seen_urls.add(url)
        sources.append(
            {
                "title": web.get("title") or url,
                "url": url,
                "takeaway": " ".join(takeaways[index]),
            }
        )
    return sources[:MAX_WEB_SOURCES]


def search_web_node(state: KnowledgeState) -> dict[str, Any]:
    """Researches the web with Gemini's Google Search tool."""
    profile = state["profile"]
    response = _web_llm().invoke(_build_query(profile))

    grounding = response.response_metadata.get("grounding_metadata") or {}
    sources = _sources_from_grounding(grounding)
    queries = ", ".join(grounding.get("web_search_queries") or [])
    return {
        "knowledge": sources,
        "log": [f"search_web: found {len(sources)} sources (queries: {queries or 'none'})"],
    }


def build_knowledge_subgraph() -> CompiledStateGraph:
    builder = StateGraph(KnowledgeState)
    builder.add_node("search_memory", search_memory_node)
    builder.add_node("search_web", search_web_node)
    builder.add_edge(START, "search_memory")
    builder.add_edge(START, "search_web")
    builder.add_edge("search_memory", END)
    builder.add_edge("search_web", END)
    return builder.compile()
