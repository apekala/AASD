"""Tests of the training assessor with a scripted fake chat model (no network)."""

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.store.memory import InMemoryStore

from src.history import (
    get_training,
    load_history,
    save_accepted_plan,
    save_training,
)
from src.nodes import assessor
from src.nodes.training import assess_training
from src.state import AppState, Plan
from src.training_models import TrainingRecord

USER = "tester"
CURRENT_ID = "current"


class ScriptedChat(BaseChatModel):
    """Returns the scripted messages in order (the last one repeats) and records its inputs."""

    script: list[AIMessage]
    seen: list[list[BaseMessage]] = []
    calls: int = 0

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def _generate(self, messages: list[BaseMessage], stop=None, run_manager=None, **kwargs: Any) -> ChatResult:
        self.seen.append(list(messages))
        # A fresh id per reply: `add_messages` replaces a message that has a known id.
        reply = self.script[min(self.calls, len(self.script) - 1)].model_copy(update={"id": None})
        self.calls += 1
        return ChatResult(generations=[ChatGeneration(message=reply)])


def tool_call(call_id: str, before: str, count: int = 5) -> dict[str, Any]:
    return {"name": "read_older_trainings", "args": {"before": before, "count": count}, "id": call_id}


def calls(*tool_calls: dict[str, Any]) -> AIMessage:
    return AIMessage(content="", tool_calls=list(tool_calls))


def answer(severity: str, reason: str = "because") -> AIMessage:
    return AIMessage(content=json.dumps({"severity": severity, "reason": reason}))


def record(training_id: str, performed_at: datetime, summary: str) -> TrainingRecord:
    return TrainingRecord(
        id=training_id,
        performed_at=performed_at,
        performed_at_estimated=False,
        received_at=performed_at,
        source="test",
        activity="running",
        summary=summary,
        metrics={},
        raw=summary,
    )


PLAN: Plan = {
    "version": 3,
    "summary": "Run three times a week",
    "sessions": ["Mon easy", "Wed tempo", "Sat long"],
    "rationale": "base building",
    "sources": [],
    "is_draft": False,
}


@pytest.fixture
def store() -> InMemoryStore:
    store = InMemoryStore()
    now = datetime(2026, 6, 1, tzinfo=UTC)
    save_accepted_plan(store, USER, PLAN)
    save_training(store, USER, record(CURRENT_ID, now, "the new training"))
    for days_ago in (3, 10, 17):
        save_training(
            store,
            USER,
            record(f"old{days_ago}", now - timedelta(days=days_ago), f"older training {days_ago}d"),
        )
    return store


def run_assess(store: InMemoryStore, monkeypatch: pytest.MonkeyPatch, model: ScriptedChat) -> dict[str, Any]:
    """Runs `assess_training` as a node of the real kind of graph: parent store, config."""
    monkeypatch.setattr(assessor, "_llm", lambda: model)
    builder = StateGraph(AppState)
    builder.add_node("assess_training", assess_training)
    builder.add_node("create_plan", lambda state: {"log": ["create_plan reached"]})
    builder.add_edge(START, "assess_training")
    builder.add_edge("create_plan", END)
    graph = builder.compile(store=store)
    return graph.invoke(
        {"training_id": CURRENT_ID}, {"configurable": {"user_id": USER, "thread_id": "t"}}
    )


def tool_messages(model: ScriptedChat) -> list[str]:
    """Contents of the tool messages the model saw on its last call."""
    return [str(m.content) for m in model.seen[-1] if m.type == "tool"]


def test_no_tool_use(store: InMemoryStore, monkeypatch: pytest.MonkeyPatch) -> None:
    model = ScriptedChat(script=[answer("none")])
    result = run_assess(store, monkeypatch, model)
    assert model.calls == 1
    assert "create_plan reached" not in result["log"]
    assert "0 reads" in result["log"][0]
    diagnosis = get_training(store, USER, CURRENT_ID).diagnosis
    assert diagnosis is not None and diagnosis.severity == "none" and diagnosis.plan_version == 3


def test_parallel_tool_calls_read_the_users_older_trainings(
    store: InMemoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = ScriptedChat(
        script=[
            calls(
                tool_call("a", "2026-05-25T00:00:00+00:00", 5),  # older than 7 days
                tool_call("b", "2026-05-16T00:00:00"),  # naive datetime is read as UTC
            ),
            answer("minor"),
        ]
    )
    result = run_assess(store, monkeypatch, model)
    assert model.calls == 2
    first, second = tool_messages(model)
    assert "older training 10d" in first and "older training 17d" in first
    assert "older training 3d" not in first
    assert "older training 17d" in second and "older training 10d" not in second
    assert "the new training" not in first + second  # the assessed training is excluded
    assert "2 reads" in result["log"][0]


def test_bad_date_is_returned_to_the_model(
    store: InMemoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = ScriptedChat(script=[calls(tool_call("a", "last tuesday")), answer("none")])
    run_assess(store, monkeypatch, model)
    assert tool_messages(model) == ["'last tuesday' is not an ISO 8601 datetime."]


def test_no_older_trainings(store: InMemoryStore, monkeypatch: pytest.MonkeyPatch) -> None:
    model = ScriptedChat(script=[calls(tool_call("a", "2000-01-01T00:00:00+00:00")), answer("none")])
    run_assess(store, monkeypatch, model)
    assert tool_messages(model) == ["There are no older trainings."]


def test_high_severity_saves_feedback_and_replans(
    store: InMemoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = run_assess(store, monkeypatch, ScriptedChat(script=[answer("major", "knee pain")]))
    assert "create_plan reached" in result["log"]
    assert load_history(store, USER)["feedback"] == ["Training deviation (major): knee pain"]
    diagnosis = get_training(store, USER, CURRENT_ID).diagnosis
    assert diagnosis is not None and diagnosis.severity == "major"


def test_low_severity_ends_without_feedback(
    store: InMemoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = run_assess(store, monkeypatch, ScriptedChat(script=[answer("minor")]))
    assert "create_plan reached" not in result["log"]
    assert load_history(store, USER)["feedback"] == []


def test_runaway_loop_hits_the_recursion_limit(
    store: InMemoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = ScriptedChat(script=[calls(tool_call("a", "2026-05-25T00:00:00+00:00"))])
    with pytest.raises(GraphRecursionError):
        run_assess(store, monkeypatch, model)
    assert model.calls < 10
