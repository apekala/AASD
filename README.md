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

Copy `.env.example` to `.env` in the repo root and set `GOOGLE_API_KEY`. Get the key from [Google AI Studio](https://aistudio.google.com/apikey).

## Start the LangGraph server

Serves the same graph over HTTP so the CLI and [LangSmith Studio](https://smith.langchain.com/studio/?baseUrl=http://127.0.0.1:2024) can drive it.

```bash
uv run langgraph dev
```

Keep it running; the CLI below connects to it.

- API: http://127.0.0.1:2024
- API docs: http://127.0.0.1:2024/docs
- Studio: https://smith.langchain.com/studio/?baseUrl=http://127.0.0.1:2024

The server reads `.env`. `LANGSMITH_TRACING=false` keeps a local test off LangSmith. A run that does not send `user_id` uses `default-user`. In Studio, start a run with input `{"run_type": "first_run"}`. When the graph pauses, resume with the same `{question_id: answer}` map the CLI sends.

## Run the CLI

With the server running, open a second terminal:

```bash
uv run aasd                                    # connects to http://127.0.0.1:2024
uv run aasd --server http://host:port          # another server
uv run --env-file .env aasd --local            # no server: runs the graph in this process
```

## Register a training

After the first plan, choose "Register a training" in the CLI and type a description or paste data from any app. See [User interaction](docs/ui.md#registering-a-training) for what happens next and how other apps can send trainings.

## Visualize the graph

```bash
uv run python -m src.visualize
```

Prints ASCII to the terminal and saves `graph.mmd` and `graph.png` to `out/` (gitignored). The PNG needs internet access.
