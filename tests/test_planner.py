"""Tests for the planner tool loop and knowledge tools (no network)."""

import json
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.store.memory import InMemoryStore

from src.config import MAX_GAP_ROUNDS
from src.history import load_knowledge, save_facts, save_knowledge
from src.nodes import planner, researcher
from src.nodes.planner import FINAL_PLAN_INSTRUCTION, create_plan
from src.state import AppState
from fakes import ScriptedChat, tool_messages

USER = "tester"


def _fake_embed(texts: list[str]) -> list[list[float]]:
    """Map sport keywords to 3D vectors for offline semantic search tests."""
    return [
        [
            1.0
            if any(w in text.lower() for w in ("run", "marathon", "5k", "interval", "mileage"))
            else 0.0,
            1.0 if any(w in text.lower() for w in ("swim", "pool", "freestyle")) else 0.0,
            1.0 if any(w in text.lower() for w in ("cycle", "bike", "cadence")) else 0.0,
        ]
        for text in texts
    ]


def knowledge_call(call_id: str, query: str, count: int | None = None) -> dict[str, Any]:
    args: dict[str, Any] = {"query": query}
    if count is not None:
        args["count"] = count
    return {"name": "search_knowledge", "args": args, "id": call_id}


def web_call(call_id: str, query: str) -> dict[str, Any]:
    return {"name": "search_web", "args": {"query": query}, "id": call_id}


def tool_calls(*items: dict[str, Any]) -> AIMessage:
    return AIMessage(content="", tool_calls=list(items))


def plan_answer(
    sources: list[str] | None = None,
    missing_user_info: list[dict[str, str]] | None = None,
) -> AIMessage:
    payload: dict[str, Any] = {
        "plan": {
            "summary": "Run 3 times per week.",
            "sessions": ["Mon: easy run, 30 min", "Wed: intervals, 25 min", "Sat: long run, 45 min"],
            "rationale": "Fits beginner volume.",
            "sources": sources or [],
        },
        "missing_user_info": missing_user_info or [],
    }
    return AIMessage(content=json.dumps(payload))


@pytest.fixture
def store() -> InMemoryStore:
    mem = InMemoryStore(
        index={
            "embed": _fake_embed,
            "dims": 3,
            "fields": ["title", "takeaway", "topic", "sport"],
        }
    )
    save_facts(mem, USER, {"sport": "running", "level": "Beginner", "days_per_week": "3"})
    return mem


def run_plan(
    store: InMemoryStore,
    monkeypatch: pytest.MonkeyPatch,
    model: ScriptedChat,
    initial_state: AppState | None = None,
) -> dict[str, Any]:
    """Run `create_plan` inside a minimal graph with real store and config."""
    monkeypatch.setattr(planner, "_llm", lambda: model)
    builder = StateGraph(AppState)
    builder.add_node("create_plan", create_plan)
    builder.add_node("ask_followup_poll", lambda state: {"log": ["ask_followup_poll reached"]})
    builder.add_node("ask_plan_review", lambda state: {"log": ["ask_plan_review reached"]})
    builder.add_edge(START, "create_plan")
    builder.add_edge("ask_followup_poll", END)
    builder.add_edge("ask_plan_review", END)
    graph = builder.compile(store=store)
    return graph.invoke(
        initial_state or {},
        {"configurable": {"user_id": USER, "thread_id": "t"}},
    )


def test_prompt_excludes_preloaded_knowledge(
    store: InMemoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    save_knowledge(
        store,
        [{"title": "Stored Guide", "url": "https://example.test/stored", "takeaway": "Run easy."}],
        "running base",
        {"sport": "running"},
    )
    model = ScriptedChat(script=[plan_answer()])
    run_plan(store, monkeypatch, model)

    human_text = str(model.seen[0][1].content)
    assert "sport: running" in human_text
    assert "Stored Guide" not in human_text


def test_search_knowledge_matches_semantically_and_rejects_empty_query(
    store: InMemoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    save_knowledge(
        store,
        [{"title": "Marathon Base", "url": "https://example.test/run", "takeaway": "Keep easy runs slow."}],
        "running marathon",
        {"sport": "running"},
    )
    save_knowledge(
        store,
        [{"title": "Pool Drills", "url": "https://example.test/swim", "takeaway": "Focus on catch phase."}],
        "swimming freestyle",
        {"sport": "swimming"},
    )
    model = ScriptedChat(
        script=[
            tool_calls(
                knowledge_call("k1", "marathon easy pace", count=1),
                knowledge_call("k2", "   "),
            ),
            plan_answer(sources=["https://example.test/run"]),
        ]
    )
    result = run_plan(store, monkeypatch, model)

    assert model.calls == 2
    first, second = tool_messages(model)
    assert first == "- Marathon Base (https://example.test/run): Keep easy runs slow."
    assert second == "Query is empty."
    assert result["plan"]["sources"] == ["https://example.test/run"]
    assert "2 knowledge searches, 0 web searches" in result["log"][0]
    assert "ask_plan_review reached" in result["log"]


def test_search_knowledge_no_matches(
    store: InMemoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = ScriptedChat(
        script=[tool_calls(knowledge_call("k1", "cycling cadence")), plan_answer()]
    )
    run_plan(store, monkeypatch, model)
    assert tool_messages(model) == ["No stored knowledge matches this query."]


def test_search_knowledge_filters_low_relevance_results(
    store: InMemoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    save_knowledge(
        store,
        [
            {
                "title": "Running guide",
                "url": "https://example.test/running",
                "takeaway": "Build running volume gradually.",
            }
        ],
        "running marathon",
        {"sport": "running"},
    )
    model = ScriptedChat(
        script=[tool_calls(knowledge_call("k1", "swimming freestyle")), plan_answer()]
    )

    run_plan(store, monkeypatch, model)

    assert tool_messages(model)[0] == "No stored knowledge matches this query."


def test_search_web_extracts_cited_sources_and_stores_them_for_reuse(
    store: InMemoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    web_model = ScriptedChat(
        script=[
            AIMessage(
                content="Intervals build VO2max.",
                response_metadata={
                    "grounding_metadata": {
                        "grounding_chunks": [
                            {"web": {"title": "Running Science", "uri": "https://example.test/vo2"}},
                            {"web": {"title": "Uncited Page", "uri": "https://example.test/uncited"}},
                            {"web": {"title": "Duplicate", "uri": "https://example.test/vo2"}},
                        ],
                        "grounding_supports": [
                            {
                                "segment": {"text": "Short intervals improve 5k speed."},
                                "grounding_chunk_indices": [0, 2],
                            }
                        ],
                    }
                },
            )
        ]
    )
    monkeypatch.setattr(researcher, "_research_llm", lambda: web_model)

    model = ScriptedChat(
        script=[
            tool_calls(knowledge_call("k1", "5k interval training")),
            tool_calls(web_call("w1", "5k interval training")),
            tool_calls(knowledge_call("k2", "5k interval training")),
            plan_answer(sources=["https://example.test/vo2"]),
        ]
    )
    result = run_plan(store, monkeypatch, model)

    assert web_model.calls == 1
    web_prompt = str(web_model.seen[0][0].content)
    assert "5k interval training" in web_prompt and "sport: running" in web_prompt

    first, second, third = tool_messages(model)
    assert first == "No stored knowledge matches this query."
    assert second == "- Running Science (https://example.test/vo2): Short intervals improve 5k speed."
    assert third == second
    assert [s["url"] for s in load_knowledge(store, "5k interval training")] == [
        "https://example.test/vo2"
    ]
    assert "2 knowledge searches, 1 web searches" in result["log"][0]


def test_search_web_uncited_and_empty_fallbacks(
    store: InMemoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    web_model = ScriptedChat(
        script=[
            AIMessage(content="Build mileage by 10% per week."),
            AIMessage(content="   "),
        ]
    )
    monkeypatch.setattr(researcher, "_research_llm", lambda: web_model)

    model = ScriptedChat(
        script=[
            tool_calls(web_call("w1", "weekly mileage limit")),
            tool_calls(web_call("w2", "empty query result")),
            plan_answer(sources=["uncited:weekly mileage limit"]),
        ]
    )
    run_plan(store, monkeypatch, model)

    first, second = tool_messages(model)
    assert first == "- Web search summary (uncited:weekly mileage limit): Build mileage by 10% per week."
    assert second == "Web search returned no results."
    assert [s["url"] for s in load_knowledge(store, "weekly mileage limit")] == [
        "uncited:weekly mileage limit"
    ]


def test_missing_user_info_routes_to_followup_and_final_round_forces_final_plan(
    store: InMemoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    gap = [{"topic": "knee_pain", "description": "Tell us if you have knee pain."}]
    draft_result = run_plan(
        store, monkeypatch, ScriptedChat(script=[plan_answer(missing_user_info=gap)]), {"gap_rounds": 0}
    )
    assert draft_result["plan"]["is_draft"] is True
    assert draft_result["gap_rounds"] == 1
    assert "ask_followup_poll reached" in draft_result["log"]

    final_model = ScriptedChat(script=[plan_answer(missing_user_info=gap)])
    final_result = run_plan(store, monkeypatch, final_model, {"gap_rounds": MAX_GAP_ROUNDS})
    assert FINAL_PLAN_INSTRUCTION in str(final_model.seen[0][1].content)
    assert final_result["plan"]["is_draft"] is False
    assert final_result["information_gaps"] == []
    assert "ask_plan_review reached" in final_result["log"]


def test_runaway_planner_loop_hits_recursion_limit(
    store: InMemoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = ScriptedChat(script=[tool_calls(knowledge_call("k1", "running"))])
    with pytest.raises(GraphRecursionError):
        run_plan(store, monkeypatch, model)
    assert model.calls < 10
