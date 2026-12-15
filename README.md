# AASD

Multi-agent training assistant (LangGraph prototype).

Docs: [nodes](docs/nodes.md) · [data](docs/data.md) · [user interaction](docs/ui.md)

## Setup

Needs [uv](https://docs.astral.sh/uv/).

```bash
uv sync
cp .env.example .env   # set GOOGLE_API_KEY (https://aistudio.google.com/apikey)
```

## Run

Start the server (API http://127.0.0.1:2024, [Studio](https://smith.langchain.com/studio/?baseUrl=http://127.0.0.1:2024)), then the CLI in a second terminal:

```bash
uv run langgraph dev
uv run aasd                            # --server URL, --user NAME (default: system user)
uv run --env-file .env aasd --local    # no server, graph runs in-process
```

Studio: set `user_id` in the run config, input `{"run_type": "first_run"}`; resume interrupts with `{question_id: answer}`. `LANGSMITH_TRACING=false` keeps local tests off LangSmith.

## Visualize the graph

```bash
uv run python -m src.visualize   # ASCII + out/graph.{mmd,png} (png needs internet)
```
