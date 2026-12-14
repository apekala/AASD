"""Researcher: a web-search agent that gathers knowledge for the planner.

It calls Gemini with the built-in Google Search tool (AI Studio), so the model
decides which queries to run, and the grounding metadata of the response tells
us which web pages backed each statement.
"""

from typing import Any

from langchain_core.runnables import RunnableConfig
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.store.base import BaseStore

from src.config import MAX_WEB_SOURCES, MODEL_NAME
from src.history import load_history, save_knowledge, user_id_from
from src.state import AppState, Source

RESEARCH_PROMPT = (
    "Search the web for evidence-based information that answers the research requests "
    "below, taking the athlete's details into account, and summarize the key findings.\n\n"
    "Research requests:\n{requests}\n\n"
    "Athlete details:\n{facts}"
)


def _research_llm() -> Any:
    return ChatGoogleGenerativeAI(model=MODEL_NAME).bind_tools([{"google_search": {}}])


def _build_query(requests: list[str], facts: dict[str, str]) -> str:
    return RESEARCH_PROMPT.format(
        requests="\n".join(f"- {request}" for request in requests),
        facts="\n".join(f"- {key}: {value}" for key, value in facts.items()) or "- (none)",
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


def search_web(state: AppState, config: RunnableConfig, store: BaseStore) -> AppState:
    """Researches the planner's requests on the web and adds the findings to knowledge.

    The findings are also saved to the user's history in the store.
    """
    requests = state.get("research_requests") or []
    if not requests:
        raise ValueError("search_web: no research_requests in state")

    user_id = user_id_from(config)
    facts = load_history(store, user_id)["user_facts"]
    response = _research_llm().invoke(_build_query(requests, facts))

    grounding = response.response_metadata.get("grounding_metadata") or {}
    sources = _sources_from_grounding(grounding)
    if not sources:
        # Keep the uncited answer so the research is not lost. The URL is unique per
        # request set because knowledge is de-duplicated by URL.
        sources = [
            {
                "title": "Web search summary",
                "url": f"uncited:{'; '.join(requests)}",
                "takeaway": response.text,
            }
        ]
    save_knowledge(store, user_id, sources)
    queries = ", ".join(grounding.get("web_search_queries") or [])
    return {
        "research_requests": [],
        "log": [f"search_web: found {len(sources)} sources (queries: {queries or 'none'})"],
    }