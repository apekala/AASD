# User interaction

Currently the only UI is a terminal CLI (`src/main.py`, run with `uv run --env-file .env aasd`). It is a thin client: it starts graph runs and answers the graph's questions. All logic lives in the graph (see [nodes.md](nodes.md)).

## Session

1. **First run**: the CLI starts a `first_run`. The user answers the initial poll, the system builds a plan (possibly researching and asking follow-up questions), and the user accepts or rejects it.
2. **Menu** (repeats until an empty line):
   - `1` – tell the system about a change in goals or constraints → `follow_up` run, new plan.
   - `2` – register a training → `register_training` run; may trigger a new plan.

The whole session uses one thread, so later runs see everything learned so far; long-term knowledge about the user is kept in the history store.

## How questions reach the user

The graph pauses with `interrupt()` and hands over an `Interaction` (`src/state.py`): an optional plan to show, plus questions. The UI shows them and resumes the graph with `{question_id: answer}`.

| Question kind | Meaning | Answer |
|---|---|---|
| `fact` | Information about the user. Empty options = free text. | Saved as a user fact. |
| `verdict` | Accept/reject a plan (or draft). Must be one of the options. | Sets `plan_accepted`. |

If the chosen option is listed in `reason_for` (e.g. "Reject plan"), the UI must also send a free-text reason under `reason_key(question_id)`; it is saved as feedback.

While running, the CLI prints each node's `log` lines, so the user sees what the system is doing.

## Plan review

- **Draft**: if the planner still needs user info, the plan is shown as a draft next to the follow-up questions; the user can "Improve the plan" with their answers or "Accept draft".
- **Final**: the user accepts, or rejects with a reason, which starts another planning round.

## Registering a training

Free text or any pasted app data (JSON, CSV…); the CLI reads lines until an empty one. Everything is treated as text. The system stores it, compares it with the accepted plan and recent trainings, and re-plans when the deviation is at least `REPLAN_MIN_SEVERITY`.

## Other clients

Any client (webhook, other app, UI) can drive the graph the same way: build the input with a function from `src/runs.py` (e.g. `register_training_input(raw, source)`), stream the graph, and resume interrupts with answers. `src/main.py` is the reference implementation.
