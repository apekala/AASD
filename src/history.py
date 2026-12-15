"""User history that outlives a single thread, kept in the graph's `BaseStore`.

Thread state (the checkpointer) holds the working data of one conversation. The
store holds what the system knows about a user between runs, keyed by `user_id`
(from `config["configurable"]["user_id"]`, or `DEFAULT_USER_ID` when a client omits it;
separate from `thread_id`).
Nodes receive the store through a `store: BaseStore` parameter.
"""

from datetime import datetime
from typing import TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.store.base import BaseStore

from src.config import DEFAULT_USER_ID
from src.state import Plan, Source
from src.training_models import TrainingDiagnosis, TrainingRecord

_NAMESPACE_NAME = "history"
_TRAININGS_NAMESPACE_NAME = "trainings"
# Page size used to read a user's whole training log; `search` returns 10 items by default.
_TRAININGS_PAGE_SIZE = 100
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
    """User id from the run config.

    Clients that omit it (Studio, a raw HTTP call) share `DEFAULT_USER_ID` until
    real identification exists. The CLI still sends that same id explicitly.
    """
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


# Trainings are not part of `History`: each one is its own store item, so the log can
# grow without bloating what the planner reads. Read them with `recent_trainings`.
def _trainings_namespace(user_id: str) -> tuple[str, str]:
    return (user_id, _TRAININGS_NAMESPACE_NAME)


def save_training(store: BaseStore, user_id: str, record: TrainingRecord) -> None:
    store.put(_trainings_namespace(user_id), record.id, record.model_dump(mode="json"))


def get_training(store: BaseStore, user_id: str, training_id: str) -> TrainingRecord:
    item = store.get(_trainings_namespace(user_id), training_id)
    if item is None:
        raise KeyError(f"no training {training_id} for user {user_id}")
    return TrainingRecord.model_validate(item.value)


def recent_trainings(
    store: BaseStore,
    user_id: str,
    limit: int,
    before: datetime | None = None,
    exclude_id: str | None = None,
) -> list[TrainingRecord]:
    """The user's trainings by `performed_at`, newest first.

    `before` (a `performed_at` value) pages to older trainings. The store cannot sort by
    a value field, so the whole log is loaded and sorted here.
    """
    records: list[TrainingRecord] = []
    offset = 0
    while True:
        page = store.search(
            _trainings_namespace(user_id), limit=_TRAININGS_PAGE_SIZE, offset=offset
        )
        records.extend(TrainingRecord.model_validate(item.value) for item in page)
        if len(page) < _TRAININGS_PAGE_SIZE:
            break
        offset += _TRAININGS_PAGE_SIZE

    selected = [
        record
        for record in records
        if record.id != exclude_id and (before is None or record.performed_at < before)
    ]
    selected.sort(key=lambda record: record.performed_at, reverse=True)
    return selected[:limit]


def save_diagnosis(
    store: BaseStore, user_id: str, training_id: str, diagnosis: TrainingDiagnosis
) -> None:
    record = get_training(store, user_id, training_id)
    save_training(store, user_id, record.model_copy(update={"diagnosis": diagnosis}))
