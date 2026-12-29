"""Knowledge tools for the planner: stored knowledge search and web search.

`search_knowledge` reads shared research sources from the store.
`search_web` calls Gemini with the built-in Google Search tool, extracts cited
sources from grounding metadata, and saves them to the shared store.
"""

from functools import lru_cache
from typing import Any

from langchain.tools import ToolRuntime, tool
from langchain_google_genai import ChatGoogleGenerativeAI

from src.config import (
    KNOWLEDGE_RESULTS,
    MAX_KNOWLEDGE_RESULTS,
    MAX_WEB_SOURCES,
    MODEL_NAME,
)
from src.history import load_history, load_knowledge, save_knowledge, user_id_from
from src.state import Source

RESEARCH_PROMPT = (
    "Search the web for evidence-based information that answers the research query below. "
    "Use the athlete details as context. Summarize the key findings.\n\n"
    "Research query:\n{query}\n\n"
    "Athlete details:\n{facts}"
)


@lru_cache
def _research_llm() -> Any:
    # Create on first use so module import needs no API key.
    return ChatGoogleGenerativeAI(model=MODEL_NAME).bind_tools([{"google_search": {}}])


def _build_query(query: str, facts: dict[str, str]) -> str:
    return RESEARCH_PROMPT.format(
        query=query,
        facts="\n".join(f"- {key}: {value}" for key, value in facts.items()) or "- (none)",
    )


def _format_sources(sources: list[Source]) -> str:
    return "\n".join(
        f"- {source['title']} ({source['url']}): {source['takeaway']}"
        for source in sources
    )


def _sources_from_grounding(grounding: dict[str, Any]) -> list[Source]:
    """Convert Gemini grounding metadata into sources.

    Each grounding chunk is a web page. Each grounding support links a sentence of
    the answer to one or more chunks. A source takeaway joins the answer sentences
    that cite that chunk. Uncited chunks are ignored.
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


@tool
def search_knowledge(
    query: str,
    runtime: ToolRuntime,
    count: int = KNOWLEDGE_RESULTS,
) -> str:
    """Search stored training knowledge with a focused query.

    Return up to `count` matching sources with title, URL, and takeaway.
    """
    clean_query = query.strip()
    if not clean_query:
        return "Query is empty."
    assert runtime.store is not None
    limit = max(1, min(count, MAX_KNOWLEDGE_RESULTS))
    sources = load_knowledge(runtime.store, clean_query, limit=limit)
    if not sources:
        return "No stored knowledge matches this query."
    return _format_sources(sources)


@tool
def search_web(query: str, runtime: ToolRuntime) -> str:
    """Search the web for training knowledge and store the found sources.

    Use this tool only after `search_knowledge` does not give enough information.
    """
    clean_query = query.strip()
    if not clean_query:
        return "Query is empty."
    assert runtime.store is not None

    user_id = user_id_from(runtime.config)
    facts = load_history(runtime.store, user_id)["user_facts"]
    response = _research_llm().invoke(_build_query(clean_query, facts))

    grounding = response.response_metadata.get("grounding_metadata") or {}
    sources = _sources_from_grounding(grounding)
    if not sources:
        summary = response.text.strip()
        if not summary:
            return "Web search returned no results."
        # Keep the uncited answer so the research result is not lost.
        sources = [
            {
                "title": "Web search summary",
                "url": f"uncited:{clean_query}",
                "takeaway": summary,
            }
        ]
    save_knowledge(runtime.store, sources, clean_query, facts)
    return _format_sources(sources)


RESEARCH_TOOLS = [search_knowledge, search_web]
