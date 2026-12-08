"""User history that outlives a single thread, kept in the graph's `BaseStore`.

Thread state (the checkpointer) holds the working data of one conversation. The
store holds what the system knows about a user between runs, keyed by `user_id`
(taken from `config["configurable"]["user_id"]`, separate from `thread_id`).
Nodes receive the store through a `store: BaseStore` parameter.
"""

from typing import TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.store.base import BaseStore

from src.state import Plan, Source

_NAMESPACE_NAME = "history"
_FACTS = "user_facts"
_PLANS = "accepted_plans"
_FEEDBACK = "feedback"
_KNOWLEDGE = "knowledge"


class History(TypedDict):
    user_facts: dict[str, str]
    accepted_plans: list[Plan]
    feedback: list[str]
    knowledge: list[Source]


def merge_dicts(left: dict[str, str], right: dict[str, str]) -> dict[str, str]:
    """Later values win, so any source can add or correct facts."""
    return {**left, **right}


def add_unique_by_url(left: list[Source], right: list[Source]) -> list[Source]:
    """Appends sources whose URL is not in the list yet."""
    merged = list(left)
    seen_urls = {source["url"] for source in merged}
    for source in right:
        if source["url"] not in seen_urls:
            seen_urls.add(source["url"])
            merged.append(source)
    return merged


def user_id_from(config: RunnableConfig) -> str:
    user_id = config.get("configurable", {}).get("user_id")
    if not user_id:
        raise ValueError('config["configurable"]["user_id"] is required to use the history store')
    return user_id


def _namespace(user_id: str) -> tuple[str, str]:
    return (user_id, _NAMESPACE_NAME)


def _get(store: BaseStore, user_id: str, key: str, default: dict) -> dict:
    item = store.get(_namespace(user_id), key)
    return item.value if item is not None else default


def load_history(store: BaseStore, user_id: str) -> History:
    return {
        "user_facts": _get(store, user_id, _FACTS, {}),
        "accepted_plans": _get(store, user_id, _PLANS, {"items": []})["items"],
        "feedback": _get(store, user_id, _FEEDBACK, {"items": []})["items"],
        "knowledge": _get(store, user_id, _KNOWLEDGE, {"items": []})["items"],
    }


def save_facts(store: BaseStore, user_id: str, facts: dict[str, str]) -> None:
    if facts:
        merged = merge_dicts(_get(store, user_id, _FACTS, {}), facts)
        store.put(_namespace(user_id), _FACTS, merged)


def save_accepted_plan(store: BaseStore, user_id: str, plan: Plan) -> None:
    plans = _get(store, user_id, _PLANS, {"items": []})["items"]
    store.put(_namespace(user_id), _PLANS, {"items": [*plans, plan]})


def save_feedback(store: BaseStore, user_id: str, feedback: str) -> None:
    items = _get(store, user_id, _FEEDBACK, {"items": []})["items"]
    store.put(_namespace(user_id), _FEEDBACK, {"items": [*items, feedback]})


def save_knowledge(store: BaseStore, user_id: str, sources: list[Source]) -> None:
    items = _get(store, user_id, _KNOWLEDGE, {"items": []})["items"]
    store.put(_namespace(user_id), _KNOWLEDGE, {"items": add_unique_by_url(items, sources)})
