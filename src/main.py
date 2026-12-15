"""Interactive CLI. Run from the repo root: `python -m src.main`."""

import uuid
from typing import Any

from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from src.config import DEFAULT_USER_ID
from src.graph import build_graph
from src.runs import first_run_input, follow_up_input, register_training_input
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
        if answer in question.get("reason_for", []):
            answers[reason_key(question["id"])] = ask_reason()
    return answers


def run(graph: CompiledStateGraph, config: Any, graph_input: AppState) -> None:
    """Runs the graph until it ends, answering every interrupt through the terminal."""
    next_input: Any = graph_input
    while True:
        answers: dict[str, str] | None = None
        for chunk in graph.stream(next_input, config, stream_mode="updates"):
            for node, update in chunk.items():
                if node == "__interrupt__":
                    answers = ask_interaction(update[0].value)
                else:
                    for line in (update or {}).get("log", []):
                        print(line)
        if answers is None:
            return
        next_input = Command(resume=answers)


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
    graph = build_graph()
    # One thread for the whole session, so follow-up runs see everything learned so far.
    config = {"configurable": {"thread_id": str(uuid.uuid4()), "user_id": DEFAULT_USER_ID}}

    run(graph, config, first_run_input())
    while True:
        choice = input(
            "\nWhat next?\n  1. Tell me about a change in my goals or constraints\n"
            "  2. Register a training\n(empty line to quit) > "
        ).strip()
        if not choice:
            break
        if choice == "1":
            update = input("\nWhat changed? > ").strip()
            if update:
                run(graph, config, follow_up_input(update))
        elif choice == "2":
            training = read_multiline("\nDescribe the training, or paste data from an app.")
            if training:
                run(graph, config, register_training_input(training))
        else:
            print("Please choose 1 or 2.")

    print("\nDone.")


if __name__ == "__main__":
    main()
