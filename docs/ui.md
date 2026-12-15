# User interaction

Client: terminal CLI ([`src/main.py`](../src/main.py), `uv run aasd`). It only starts runs and answers questions; all logic is in the graph ([nodes](nodes.md)). Studio and other clients drive the same graph with the builders in [`src/runs.py`](../src/runs.py); they must send `user_id` in the run config.

## Session

| Step | What happens |
|---|---|
| Start | `--user` or system username picks the profile ([data](data.md)) |
| New user | `first_run`: initial poll, plan, accept/reject |
| Returning user | skips setup, goes to the menu |
| Menu `1` | goals/constraints changed: `follow_up` run, new plan |
| Menu `2` | register a training (free text or pasted JSON/CSV, end with an empty line): `register_training` run, re-plans if deviation ≥ `REPLAN_MIN_SEVERITY` |

One thread per session. The CLI prints each node's `log` lines.

## Questions

The graph pauses with `interrupt()` and sends an `Interaction` (plan to show + questions). The client resumes with `{question_id: answer}`.

| Kind | Answer |
|---|---|
| `fact` | saved as a user fact; empty options = free text |
| `verdict` | one of the options; sets `plan_accepted` |

If the chosen option is in `reason_for` (e.g. "Reject plan"), the client also sends a reason under `reason_key(question_id)`; it is saved as feedback.

A plan is shown as a **draft** while the planner still needs user info (user can "Improve the plan" or "Accept draft"), otherwise as **final**.
