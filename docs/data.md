# Data

| | Graph state | History store |
|---|---|---|
| Scope | one thread (one CLI session) | per user, or shared by all |
| Schema | `AppState` in [`state.py`](../src/state.py) | [`history.py`](../src/history.py), [`training_models.py`](../src/training_models.py) |
| Access | node arg `state` | node arg `store`, only via `history.py` |

Anything that must outlive a thread goes in the store.

`config["configurable"]` needs `thread_id` (selects state) and `user_id` (selects store data; no authentication). The CLI sets `user_id` from `--user`, else the system username.

## Store namespaces

User part of a namespace is `user_id` with `.` and `%` escaped (the store forbids `.`).

| Namespace | Scope | Holds | Items |
|---|---|---|---|
| `(user, "facts")` | user | facts from questions | one per fact key |
| `(user, "plans")` | user | accepted plans | one per plan |
| `(user, "feedback")` | user | rejection reasons, updates, deviations | one per entry |
| `(user, "trainings")` | user | `TrainingRecord` with diagnosis | one per training |
| `("shared", "knowledge")` | all users | research sources with topic/sport metadata | one per URL hash; 180-day retention based on Store `updated_at` |

- One item per entry, so concurrent runs never overwrite each other.
- `load_history` returns facts, plans, and feedback. The planner searches shared knowledge through the `search_knowledge` tool and stores new web sources through the `search_web` tool.
- Shared knowledge is indexed with Gemini embeddings, expires after 180 days, and is pruned to at most 500 entries during knowledge reads and writes. `search_knowledge` only returns results with a semantic similarity score of at least `MIN_KNOWLEDGE_SCORE`; results without a score are excluded.
- The local CLI uses an in-memory store, so its data is lost when the process exits. `langgraph dev` configures semantic indexing for its store; use a persistent store backend for durable deployments.
- A user with facts is "known": the CLI skips the setup poll for them.

## Adding data

| You want | Do |
|---|---|
| a per-run field | add to `AppState`; reset in `planning_round_reset` if each planning round starts fresh |
| per-user data | new group in `history.py`, one item per entry |
| data for all users | fixed namespace like `("shared", "knowledge")` |
