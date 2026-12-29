# Nodes

The system is one [LangGraph](https://langchain-ai.github.io/langgraph/) graph (`src/graph.py`) with a shared state (`src/state.py`). Every node is a role in the multi-agent design; the model for all LLM calls is `MODEL_NAME` in `src/config.py` (Gemini).

Topology (generated, see [Graph drawing](#graph-drawing)): ![graph](../out/graph.png)

## Nodes by agent

| Agent | Node | What it does | LLM call | LLM input | Tools | LLM output |
|---|---|---|---|---|---|---|
| Coordinator | `route_run` | Entry router (conditional edge on `START`, not a node). Picks the entry by `run_type`. | no | – | – | – |
| Coordinator | `apply_user_update` | Saves the user's change as feedback, resets the planning round. | no | – | – | – |
| Interviewer | `ask_initial_poll` | Asks the fixed first poll (sport, level, days per week, goal). For a known user it updates their facts. | no | – | – | – |
| Interviewer | `ask_followup_poll` | Turns the planner's information gaps into questions, plus a draft-verdict question. Only prepares the poll; `create_plan` asks it. | yes | gaps + known user facts | none | list of questions |
| Interviewer | `ask_plan_review` | Shows the ready plan; the user accepts or rejects it (a reason is required for rejection). | no | – | – | – |
| Planner | `create_plan` | Writes the plan and decides what is missing. Asks a pending follow-up poll first. | yes | user facts, relevant knowledge, feedback, previous plan | LangGraph Store semantic search | plan, research requests, user gaps |
| Researcher | `search_web` | Researches the planner's requests and saves sources as knowledge. | yes | research requests + user facts | Gemini built-in Google Search | free-text summary; sources are taken from grounding metadata |
| Training analyst | `register_training` | Turns any raw text (free text, JSON, CSV) into a stored training record. | yes | raw report + receive time | none | date, activity, summary, metrics |
| Training analyst | `assess_training` | Diagnoses the training against the last accepted plan (severity `none`…`major`). Runs the `assess_loop` subgraph (`src/nodes/assessor.py`): the LLM calls `read_older_trainings` as often as it wants (also several at once, run by a `ToolNode`) and ends by answering with the diagnosis as schema-constrained JSON. | yes | user facts, accepted plan, new training, `RECENT_TRAININGS` newest trainings with earlier diagnoses | `read_older_trainings(before, count)` | `read_older_trainings` calls, then severity + reason |

"Structured output" means the LLM must answer in a fixed schema; it is not a tool the agent chooses to use.

Nodes read and write user history (facts, feedback, accepted plans, trainings) and the knowledge shared by all users in the store (`src/history.py`); the graph state only holds the current run. See [Data](data.md).

## Routing

Three mechanisms, in `src/graph.py`. There is no separate "router node": the router is a function on a conditional edge, and the other nodes route themselves.

### 1. Conditional edge: entry router

`route_run` (`src/nodes/coordinator.py`) is attached to `START` and picks the entry node from `run_type` (`src/runs.py`). It makes no LLM call and changes no state.

| Run type | Entry node |
|---|---|
| `first_run` | `ask_initial_poll` |
| `follow_up` | `apply_user_update` |
| `register_training` | `register_training` |
| `automation_update` | not implemented |

### 2. Fixed edges: single exit

The node always continues to the same next node.

| From | To |
|---|---|
| `ask_initial_poll`, `apply_user_update`, `ask_followup_poll`, `search_web` | `create_plan` |
| `register_training` | `assess_training` |

### 3. `Command(goto=...)`: the node decides

The node returns a state update together with its next node.

| From | To | When |
|---|---|---|
| `create_plan` | `search_web` | planner requested research |
| `create_plan` | `ask_followup_poll` | planner needs user info |
| `create_plan` | `ask_plan_review` | plan is final |
| `create_plan` | END | user accepted a draft in the follow-up poll |
| `ask_plan_review` | END | plan accepted |
| `ask_plan_review` | `create_plan` | plan rejected (reason becomes feedback) |
| `assess_training` | `create_plan` | severity ≥ `REPLAN_MIN_SEVERITY` (saved as feedback) |
| `assess_training` | END | lower severity, or no accepted plan yet |

Loop bound: after `MAX_GAP_ROUNDS` research/question rounds the planner is forced to return a final plan. The assessor's tool loop is the `assess_loop` subgraph, bounded by `ASSESS_RECURSION_LIMIT` (the run fails when reached). It runs inside `assess_training`, so it is not drawn in the main graph.

## Graph drawing

The drawing is generated, not maintained by hand:

```bash
uv run python -m src.visualize
```

Output (gitignored, so it exists only after you run the command): [`out/graph.png`](../out/graph.png) and [`out/graph.mmd`](../out/graph.mmd) (Mermaid source).
