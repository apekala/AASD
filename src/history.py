"""User history that outlives a single thread, kept in the graph's `BaseStore`.

Thread state (the checkpointer) holds the working data of one conversation. The
store holds what the system knows about a user between runs, keyed by `user_id`
(from `config["configurable"]["user_id"]`; separate from `thread_id`). Knowledge (research results) is the exception: it is
shared by all users.
Nodes receive the store through a `store: BaseStore` parameter.
"""

import hashlib
import time
import uuid
from datetime import datetime
from typing import TypedDict, cast

from langchain_core.runnables import RunnableConfig
from langgraph.store.base import BaseStore, Item

from src.state import Plan, Source
from src.training_models import TrainingDiagnosis, TrainingRecord

# Per-user namespaces are `(user, <group>)`; every entry is its own item, so concurrent
# runs of one user never read-modify-write the same item.
_FACTS = "facts"
_PLANS = "plans"
_FEEDBACK = "feedback"
_TRAININGS = "trainings"
# Shared by all users. User groups are the names above, so none can clash with it.
_KNOWLEDGE_NAMESPACE = ("shared", "knowledge")
# Page size used to read a whole namespace; `search` returns 10 items by default.
_PAGE_SIZE = 100


class History(TypedDict):
    user_facts: dict[str, str]
    accepted_plans: list[Plan]
    feedback: list[str]
    knowledge: list[Source]


def user_id_from(config: RunnableConfig) -> str:
    """User id from the run config.

    There is no authentication yet: the id is whatever the client claims. The CLI sends
    the name given with `--user`, or the system username.
    """
    user_id = config.get("configurable", {}).get("user_id")
    if not user_id:
        raise ValueError('config["configurable"]["user_id"] is required')
    return user_id


def _user_label(user_id: str) -> str:
    """Namespace label for a user. The store forbids periods in labels, but usernames
    like "john.doe" are common, so escape them (injectively: "%" is escaped too)."""
    return user_id.replace("%", "%25").replace(".", "%2E")


def _namespace(user_id: str, group: str) -> tuple[str, str]:
    return (_user_label(user_id), group)


def _all_items(store: BaseStore, namespace: tuple[str, ...]) -> list[Item]:
    """Every item of a namespace; `search` returns one page at a time."""
    items: list[Item] = []
    while True:
        page = store.search(namespace, limit=_PAGE_SIZE, offset=len(items))
        items.extend(page)
        if len(page) < _PAGE_SIZE:
            return items


def _log_key() -> str:
    """Key for an append-only entry: sorts by creation time, unique across runs."""
    return f"{time.time_ns():020d}-{uuid.uuid4().hex[:8]}"


def _log_values(store: BaseStore, namespace: tuple[str, ...]) -> list[dict]:
    """Values of an append-only namespace, oldest first."""
    return [item.value for item in sorted(_all_items(store, namespace), key=lambda item: item.key)]


def load_history(store: BaseStore, user_id: str) -> History:
    return {
        "user_facts": {
            item.key: item.value["value"] for item in _all_items(store, _namespace(user_id, _FACTS))
        },
        "accepted_plans": cast(list[Plan], _log_values(store, _namespace(user_id, _PLANS))),
        "feedback": [entry["text"] for entry in _log_values(store, _namespace(user_id, _FEEDBACK))],
        "knowledge": load_knowledge(store),
    }


def save_facts(store: BaseStore, user_id: str, facts: dict[str, str]) -> None:
    """One item per fact key; a later value replaces the earlier one."""
    for key, value in facts.items():
        store.put(_namespace(user_id, _FACTS), key, {"value": value})


def facts_namespace(user_id: str) -> tuple[str, str]:
    """Where a user's facts live; a user with at least one fact is a known user."""
    return _namespace(user_id, _FACTS)


def save_accepted_plan(store: BaseStore, user_id: str, plan: Plan) -> None:
    store.put(_namespace(user_id, _PLANS), _log_key(), dict(plan))


def save_feedback(store: BaseStore, user_id: str, feedback: str) -> None:
    store.put(_namespace(user_id, _FEEDBACK), _log_key(), {"text": feedback})


# Knowledge (research results) is shared by all users: web research is not personal,
# so one user's search saves the others from repeating it. One item per source, keyed
# by a hash of its URL, so a source is stored once and concurrent writes cannot clash.
def _source_key(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:32]


def save_knowledge(store: BaseStore, sources: list[Source]) -> None:
    for source in sources:
        store.put(_KNOWLEDGE_NAMESPACE, _source_key(source["url"]), dict(source))


def load_knowledge(store: BaseStore) -> list[Source]:
    return [cast(Source, item.value) for item in _all_items(store, _KNOWLEDGE_NAMESPACE)]


# Trainings are not part of `History`: each one is its own store item, so the log can
# grow without bloating what the planner reads. Read them with `recent_trainings`.
def _trainings_namespace(user_id: str) -> tuple[str, str]:
    return _namespace(user_id, _TRAININGS)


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
    records = [
        TrainingRecord.model_validate(item.value)
        for item in _all_items(store, _trainings_namespace(user_id))
    ]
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
