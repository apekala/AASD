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

## Visualize the graph

```bash
uv run python -m src.visualize
```

Prints ASCII to the terminal and saves `graph.mmd` and `graph.png` to `out/` (gitignored). The PNG needs internet access.
