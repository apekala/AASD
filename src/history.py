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
from datetime import UTC, datetime, timedelta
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
# Number of items fetched per page when scanning the namespace for pruning.
_PAGE_SIZE = 100
# Knowledge older than this is deleted, based on the store item's `updated_at`.
_KNOWLEDGE_TTL = timedelta(days=180)
# Maximum number of non-expired shared knowledge items retained.
_MAX_KNOWLEDGE_ITEMS = 500
# Default number of semantically relevant sources returned to the planner.
_KNOWLEDGE_RESULTS = 5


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
        "knowledge": [],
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


def save_knowledge(
    store: BaseStore,
    sources: list[Source],
    query: str,
    facts: dict[str, str],
) -> None:
    """Store shared research sources with searchable context and bounded retention.

    Args:
        store: Store in which shared knowledge is kept.
        sources: Sources to save, each with a title, URL, and takeaway.
        query: Research topic attached to each source for semantic retrieval.
        facts: User facts; the first value whose key contains "sport" is attached
            as sport metadata. Other facts are not stored with the source.
    """
    now = datetime.now(UTC)
    sport = next(
        (value for key, value in facts.items() if "sport" in key.lower()),
        "",
    )
    for source in sources:
        store.put(
            _KNOWLEDGE_NAMESPACE,
            _source_key(source["url"]),
            {
                **source,
                "topic": query,
                "sport": sport,
            },
        )
    _prune_knowledge(store, now)


def load_knowledge(
    store: BaseStore, query: str, limit: int = _KNOWLEDGE_RESULTS
) -> list[Source]:
    """Return the most relevant, unexpired shared research sources.

    Args:
        store: Store containing shared knowledge.
        query: Text embedded and matched against indexed source fields.
        limit: Maximum number of results; defaults to `_KNOWLEDGE_RESULTS`.
    """
    now = datetime.now(UTC)
    _prune_knowledge(store, now)
    if not query.strip():
        return []

    results = store.search(_KNOWLEDGE_NAMESPACE, query=query, limit=limit)
    sources: list[Source] = []
    for item in results:
        sources.append(
            cast(
                Source,
                {key: item.value[key] for key in ("title", "url", "takeaway")},
            )
        )
        if len(sources) == limit:
            break
    return sources


def _prune_knowledge(store: BaseStore, now: datetime) -> None:
    items = _all_items(store, _KNOWLEDGE_NAMESPACE)
    retained: list[tuple[datetime, Item]] = []
    for item in items:
        updated_at = item.updated_at
        if now - updated_at > _KNOWLEDGE_TTL:
            store.delete(_KNOWLEDGE_NAMESPACE, item.key)
        else:
            retained.append((updated_at, item))

    retained.sort(key=lambda entry: (entry[0], entry[1].key), reverse=True)
    for _, item in retained[_MAX_KNOWLEDGE_ITEMS:]:
        store.delete(_KNOWLEDGE_NAMESPACE, item.key)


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
