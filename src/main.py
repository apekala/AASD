"""Interactive CLI. Run from the repo root: `python -m src.main`."""

import uuid
from typing import Any

from langgraph.types import Command

from src.graph import build_graph
from src.nodes.interviewer import PLAN_REVIEW, POLL
from src.state import Plan, Poll


def ask_poll(poll: Poll) -> dict[str, str]:
    print(f"\n--- Poll ({poll['purpose']}) ---")
    answers: dict[str, str] = {}
    for question in poll["questions"]:
        print(f"\n{question['text']}")
        for index, option in enumerate(question["options"], start=1):
            print(f"  {index}. {option}")
        raw = input("> ").strip()
        if raw.isdigit() and 1 <= int(raw) <= len(question["options"]):
            raw = question["options"][int(raw) - 1]
        answers[question["id"]] = raw
    return answers


def ask_plan_decision(plan: Plan) -> str:
    print(f"\n--- Plan v{plan['version']} ---")
    print(plan["summary"])
    for session in plan["sessions"]:
        print(f"  - {session}")
    print(f"Why: {plan['rationale']}")
    print(f"Sources: {', '.join(plan['sources'])}")
    while True:
        raw = input("\nAccept this plan? [y/n] > ").strip().lower()
        if raw in ("y", "yes"):
            return "accepted"
        if raw in ("n", "no"):
            return "rejected"


def handle_interrupt(payload: dict[str, Any]) -> Any:
    if payload["type"] == POLL:
        return ask_poll(payload["poll"])
    if payload["type"] == PLAN_REVIEW:
        return ask_plan_decision(payload["plan"])
    raise ValueError(f"Unknown interrupt type: {payload['type']}")


def main() -> None:
    graph = build_graph()
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}
    next_input: Any = {"log": ["start"]}

    while True:
        resume_value = None
        # subgraphs=True also streams updates from inside the knowledge subgraph.
        for namespace, chunk in graph.stream(
            next_input, config, stream_mode="updates", subgraphs=True
        ):
            for node, update in chunk.items():
                if node == "__interrupt__":
                    resume_value = handle_interrupt(update[0].value)
                elif node == "researcher" and not namespace:
                    # The subgraph node's own update repeats the logs already printed
                    # from inside it.
                    continue
                else:
                    for line in (update or {}).get("log", []):
                        print(line)
        if resume_value is None:
            break
        next_input = Command(resume=resume_value)

    print("\nDone.")


if __name__ == "__main__":
    main()
