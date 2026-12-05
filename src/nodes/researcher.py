from typing import Literal

from langgraph.types import Command

from src.state import AppState, Source


def researcher(state: AppState) -> Command[Literal["planner"]]:
    """Returns sport knowledge (hardcoded) and hands control back to the planner."""
    sport = state["profile"]["sport"]
    knowledge: list[Source] = [
        {
            "title": f"Periodization basics for {sport.lower()}",
            "url": "https://example.org/periodization",
            "takeaway": "Alternate load and recovery weeks; raise volume by ~10% per week.",
        },
        {
            "title": f"Injury prevention in {sport.lower()}",
            "url": "https://example.org/injury-prevention",
            "takeaway": "Keep ~80% of sessions at low intensity; include rest days.",
        },
    ]
    return Command(
        update={
            "knowledge": knowledge,
            "log": [f"researcher: found {len(knowledge)} sources for '{sport}'"],
        },
        goto="planner",
    )
