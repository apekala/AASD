# AASD

Multi-agent training assistant (LangGraph prototype).

## Setup

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync
```

Create a `.env` file in the repo root:

```
GOOGLE_API_KEY=
```

Get the key from [Google AI Studio](https://aistudio.google.com/apikey).

## Run

```bash
uv run --env-file .env aasd
```

## Register a training

After the first plan, choose "Register a training" in the CLI and type a description or paste data from any app (JSON, CSV, free text; everything is treated as text). The system stores it with a short summary and metrics, diagnoses it against the accepted plan and your recent trainings, and plans again when the deviation is moderate or major (`REPLAN_MIN_SEVERITY` in `src/config.py`). Integrations can start the same run with `register_training_input(raw, source)` from `src/runs.py`.

## Visualize the graph

```bash
uv run python -m src.visualize
```

Prints ASCII to the terminal and saves `graph.mmd` and `graph.png` to `out/` (gitignored). The PNG needs internet access.
