from typing import Literal

from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.types import Command
from pydantic import BaseModel, Field

from src.config import MODEL_NAME
from src.state import AppState, Plan

SYSTEM_PROMPT = (
    "You are a training planner. Create a safe, realistic weekly training plan for the "
    "user, based strictly on the provided sport knowledge. If the user rejected earlier "
    "plans, address their stated reasons in the new plan."
)


class PlanDraft(BaseModel):
    """The part of the plan the LLM is responsible for."""

    summary: str = Field(description="One-sentence overview of the plan.")
    sessions: list[str] = Field(
        description="One entry per weekly session, e.g. 'Mon: easy run, 40 min'."
    )
    rationale: str = Field(
        description="Why this plan fits the user, grounded in the provided knowledge."
    )


def _build_prompt(state: AppState) -> str:
    profile = "\n".join(f"- {key}: {value}" for key, value in state["profile"].items())
    knowledge = "\n".join(
        f"- {source['title']} ({source['url']}): {source['takeaway']}"
        for source in state["knowledge"]
    )
    prompt = f"User profile:\n{profile}\n\nSport knowledge:\n{knowledge}"

    reasons = [answers.get("reason", "") for answers in state.get("rejection_reasons", [])]
    if reasons:
        rejected = "\n".join(f"- {reason}" for reason in reasons)
        prompt += f"\n\nThe user rejected previous plans for these reasons:\n{rejected}"
    return prompt


def _plan_llm() -> ChatGoogleGenerativeAI:
    return ChatGoogleGenerativeAI(model=MODEL_NAME)


def planner(state: AppState) -> Command[Literal["researcher", "coordinator"]]:
    """Builds a training plan with an LLM. Asks the researcher first if it has no knowledge yet."""
    knowledge = state.get("knowledge")
    if not knowledge:
        return Command(
            update={"log": ["planner: no knowledge yet, asking researcher"]},
            goto="researcher",
        )

    draft = _plan_llm().with_structured_output(PlanDraft).invoke(
        [("system", SYSTEM_PROMPT), ("human", _build_prompt(state))]
    )

    version = len(state.get("rejection_reasons", [])) + 1
    plan: Plan = {
        "version": version,
        "summary": draft.summary,
        "sessions": draft.sessions,
        "rationale": draft.rationale,
        "sources": [source["url"] for source in knowledge],
    }
    return Command(
        update={"plan": plan, "log": [f"planner: produced plan v{version}"]},
        goto="coordinator",
    )
