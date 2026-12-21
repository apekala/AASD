"""Interactive CLI. Run from the repo root: `python -m src.main`.

By default it connects to a running `langgraph dev` server (`--server`). With `--local`
it runs the graph inside this process instead.
"""

import argparse
import getpass
import uuid
from collections.abc import Callable, Iterator
from typing import Any, NamedTuple

from langgraph.types import Command
from langgraph_sdk import get_sync_client

from src.config import ASSISTANT_ID, DEFAULT_SERVER_URL
from src.graph import build_graph
from src.history import facts_namespace
from src.runs import first_run_input, follow_up_input, register_training_input
from src.safety import reports_emergency
from src.state import AppState, Interaction, Plan, Question, reason_key


def render_plan(plan: Plan) -> None:
    label = "Draft plan" if plan["is_draft"] else "Plan"
    print(f"\n--- {label} v{plan['version']} ---")
    print(plan["summary"])
    for session in plan["sessions"]:
        print(f"  - {session}")
    print(f"Why: {plan['rationale']}")
    print(f"Sources: {', '.join(plan['sources'])}")


def ask_question(question: Question) -> str:
    print(f"\n{question['text']}")
    options = question["options"]
    for index, option in enumerate(options, start=1):
        print(f"  {index}. {option}")
    while True:
        raw = input("> ").strip()
        if raw.isdigit() and 1 <= int(raw) <= len(options):
            return options[int(raw) - 1]
        # A verdict must be one of the options; other answers may be free text.
        if question["kind"] != "verdict":
            return raw
        for option in options:
            if raw.lower() == option.lower():
                return option
        print("Please choose one of the numbered options.")


def ask_reason() -> str:
    while True:
        reason = input("\nWhy? What should change?\n> ").strip()
        if reason:
            return reason
        print("Please give a reason.")


def ask_interaction(interaction: Interaction) -> dict[str, str]:
    plan = interaction["plan"]
    if plan is not None:
        render_plan(plan)
    answers: dict[str, str] = {}
    for question in interaction["questions"]:
        answer = ask_question(question)
        answers[question["id"]] = answer
        if reports_emergency("\n".join(answers.values())):
            break
        if answer in question.get("reason_for", []):
            answers[reason_key(question["id"])] = ask_reason()
    return answers


INTERRUPT = "__interrupt__"

# Starts or resumes a run: (graph input, answers to resume with) -> (node, update) pairs.
# An interrupt arrives as (INTERRUPT, the Interaction to show).
Streamer = Callable[[AppState | None, dict[str, str] | None], Iterator[tuple[str, Any]]]


class Backend(NamedTuple):
    stream: Streamer
    # True when the store already holds facts about the user: they finished the setup before.
    knows_user: Callable[[], bool]


def local_backend(config: dict[str, Any]) -> Backend:
    """Runs the graph in this process."""
    graph = build_graph()
    namespace = facts_namespace(config["configurable"]["user_id"])

    def stream(graph_input: AppState | None, answers: dict[str, str] | None) -> Iterator[tuple[str, Any]]:
        next_input: Any = Command(resume=answers) if answers is not None else graph_input
        for chunk in graph.stream(next_input, config, stream_mode="updates"):  # type: ignore[arg-type]
            for node, update in chunk.items():
                if node == INTERRUPT:
                    yield INTERRUPT, update[0].value
                else:
                    yield node, update

    def knows_user() -> bool:
        assert graph.store is not None
        return bool(graph.store.search(namespace, limit=1))

    return Backend(stream, knows_user)


def server_backend(url: str, config: dict[str, Any]) -> Backend:
    """Runs the graph on a LangGraph server (`langgraph dev`), one server thread per session."""
    client = get_sync_client(url=url)
    thread_id = client.threads.create()["thread_id"]
    namespace = facts_namespace(config["configurable"]["user_id"])

    def stream(graph_input: AppState | None, answers: dict[str, str] | None) -> Iterator[tuple[str, Any]]:
        parts = client.runs.stream(
            thread_id,
            ASSISTANT_ID,
            input=dict(graph_input) if graph_input is not None else None,
            command={"resume": answers} if answers is not None else None,
            config=config,
            stream_mode="updates",
        )
        for part in parts:
            if part.event == "error":
                raise RuntimeError(f"Server error: {part.data}")
            if part.event != "updates":
                continue
            for node, update in part.data.items():
                if node == INTERRUPT:
                    yield INTERRUPT, update[0]["value"]
                else:
                    yield node, update

    def knows_user() -> bool:
        return bool(client.store.search_items(namespace, limit=1)["items"])

    return Backend(stream, knows_user)


def run(stream: Streamer, graph_input: AppState) -> bool:
    """Runs the graph through its interrupts. Returns true on an emergency stop."""
    next_input: AppState | None = graph_input
    answers: dict[str, str] | None = None
    while True:
        asked: dict[str, str] | None = None
        emergency = False
        for node, update in stream(next_input, answers):
            if node == INTERRUPT:
                asked = ask_interaction(update)
            else:
                for line in (update or {}).get("log", []):
                    print(line)
                emergency = emergency or bool((update or {}).get("emergency_notice"))
        if asked is None:
            return emergency
        next_input, answers = None, asked


def read_multiline(prompt: str) -> str:
    """Reads lines until an empty one, so JSON or CSV pasted from an app stays intact."""
    print(f"{prompt} (finish with an empty line)")
    lines: list[str] = []
    while True:
        line = input("> ")
        if not line.strip():
            return "\n".join(lines).strip()
        lines.append(line)


def main() -> None:
    parser = argparse.ArgumentParser(description="Training assistant CLI.")
    parser.add_argument("--server", default=DEFAULT_SERVER_URL, help="LangGraph server URL (`langgraph dev`)")
    parser.add_argument("--local", action="store_true", help="run the graph in this process, without a server")
    parser.add_argument(
        "--user",
        default=None,
        metavar="NAME",
        help="log in as this user; default: the system username",
    )
    args = parser.parse_args()

    user_id = getpass.getuser() if args.user is None else args.user.strip()
    if not user_id:
        parser.error("--user must not be empty")
    print(f"Logged in as {user_id}")

    # One thread for the whole session, so follow-up runs see everything learned so far.
    config: dict[str, Any] = {"configurable": {"thread_id": str(uuid.uuid4()), "user_id": user_id}}
    if args.local:
        backend = local_backend(config)
    else:
        print(f"Connecting to {args.server}")
        backend = server_backend(args.server, config)
    stream = backend.stream

    # A returning user skips the setup poll and goes straight to the menu.
    if backend.knows_user():
        print("Welcome back.")
    elif run(stream, first_run_input()):
        return
    while True:
        choice = input(
            "\nWhat next?\n  1. Tell me about a change in my goals or constraints\n"
            "  2. Register a training\n(empty line to quit) > "
        ).strip()
        if not choice:
            break
        if choice == "1":
            update = input("\nWhat changed? > ").strip()
            if update and run(stream, follow_up_input(update)):
                return
        elif choice == "2":
            training = read_multiline("\nDescribe the training, or paste data from an app.")
            if training and run(stream, register_training_input(training)):
                return
        else:
            print("Please choose 1 or 2.")

    print("\nDone.")


if __name__ == "__main__":
    main()
