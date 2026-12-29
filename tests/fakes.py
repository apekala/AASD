"""Shared offline test fakes for tool-loop tests."""

from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult


class ScriptedChat(BaseChatModel):
    """Return scripted replies in order (the last reply repeats) and record inputs."""

    script: list[AIMessage]
    seen: list[list[BaseMessage]] = []
    calls: int = 0

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def _generate(
        self, messages: list[BaseMessage], stop=None, run_manager=None, **kwargs: Any
    ) -> ChatResult:
        self.seen.append(list(messages))
        # Use a fresh id per reply because `add_messages` replaces matching ids.
        reply = self.script[min(self.calls, len(self.script) - 1)].model_copy(update={"id": None})
        self.calls += 1
        return ChatResult(generations=[ChatGeneration(message=reply)])


def tool_messages(model: ScriptedChat) -> list[str]:
    """Return tool message contents seen on the last model call."""
    return [str(message.content) for message in model.seen[-1] if message.type == "tool"]
