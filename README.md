# AASD

Multi-agent training assistant (LangGraph prototype).

## Docs

- [Nodes](docs/nodes.md): agents, nodes, LLM calls, routing
- [User interaction](docs/ui.md): how users interact with the system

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

After the first plan, choose "Register a training" in the CLI and type a description or paste data from any app. See [User interaction](docs/ui.md#registering-a-training) for what happens next and how other apps can send trainings.

## Visualize the graph

```bash
uv run python -m src.visualize
```

Prints ASCII to the terminal and saves `graph.mmd` and `graph.png` to `out/` (gitignored). The PNG needs internet access.
