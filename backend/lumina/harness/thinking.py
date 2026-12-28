"""Thinking of the model that it can't read any more.

Newer Claude models (5.1 and later) send their thinking along with an answer, sealed, and get it
back with every later call. The seal also covers everything that came before it: the system prompt,
the tools and all earlier messages. When one of them has changed since, the API refuses the whole
call: "The block is bound to a different conversation". Some of these models always do that, others
may, so the same investigation can work with one model and stop with the next one.

In an investigation the prompt and the tools do change from one turn to the next: another agent
setup, a new code graph, a fault tree or a good run added, Python switched on, a turn over MCP, a
new release of LUMINA. So when the API refuses, LUMINA leaves the thinking up to there out, for
good, and sends the call once more. The agent keeps everything else: what it wrote, its tool calls,
their results and its notes. Thinking from after that stays.

The API can also drop such thinking itself (``prefix_mismatch_behavior``), but only when a beta
header reaches it, and a proxy in between may not pass that on. Leaving it out always works:
https://platform.claude.com/docs/en/build-with-claude/preserved-thinking/fix-bound-to-a-different-conversation

OpenAI's models send their reasoning along too, encrypted, when they are called over the Responses
API. OpenAI leaves out by itself what no longer fits, but refuses what another account or region
encrypted. A proxy that spreads its calls over several of them causes that, and so does a new key.
The way on is the same.
"""

import logging
from collections.abc import Callable
from typing import Annotated, Any, NotRequired

from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import AgentState, ExtendedModelResponse, PrivateStateAttr
from langchain_core.messages import AIMessage, AnyMessage
from langgraph.types import Command

from lumina.harness.middleware import TurnState

log = logging.getLogger("lumina.harness")

# Anthropic's error has no code of its own; this is the one part of its text that is said to stay
# the same. OpenAI's code is "invalid_encrypted_content", which a proxy may not pass on.
REFUSED = "block is bound to a different conversation"
NOT_READ = ("invalid_encrypted_content", "encrypted content")
LEFT_OUT_KEY = "_lumina_thinking_left_out"  # id of the last message whose thinking is left out
# "reasoning" is LangChain's own name for it, in its newer message format.
KINDS = frozenset({"thinking", "redacted_thinking", "reasoning"})


class ThinkingState(AgentState):
    _lumina_thinking_left_out: Annotated[NotRequired[str | None], PrivateStateAttr]


class LuminaThinking(AgentMiddleware):
    """Goes last, next to the model: it has to see the messages as they are sent."""

    name = "LuminaThinking"
    state_schema = ThinkingState

    def __init__(self, state: TurnState, agent_name: str = "main") -> None:
        super().__init__()
        self.state = state
        self.agent_name = agent_name
        self.said = False

    def wrap_model_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        messages = without_thinking(request.messages, request.state.get(LEFT_OUT_KEY))
        try:
            return handler(request.override(messages=messages))
        except Exception as exc:
            last = next((m.id for m in reversed(messages) if _has_thinking(m)), None)
            text = str(exc)
            not_read = any(said in text for said in NOT_READ)
            if last is None or not (REFUSED in text or not_read):
                raise
            log.warning(
                "The model refused its earlier thinking (agent %s); it is left out: %s",
                self.agent_name,
                exc,
            )
        self.state.check_cancel()
        if not self.said:  # once in a turn: behind some proxies this happens again and again
            self.said = True
            who = "The model" if self.agent_name == "main" else f"The sub-agent {self.agent_name}"
            why = (
                "another account or region behind the LLM proxy encrypted it"
                if not_read
                else "its instructions, tools or messages have changed since"
            )
            self.state.event(
                "status",
                {
                    "text": f"{who} can't use its earlier thinking any more, because {why}. LUMINA "
                    "goes on without that thinking. What the agent wrote, its tool results and "
                    "its notes are all still there."
                },
            )
        response = handler(request.override(messages=without_thinking(messages, last)))
        return ExtendedModelResponse(
            model_response=response, command=Command(update={LEFT_OUT_KEY: last})
        )


def without_thinking(messages: list[AnyMessage], last: str | None) -> list[AnyMessage]:
    """The messages, without the thinking in those up to ``last``. All of it goes, also what might
    still be valid: thinking may only be left out from the start on, without a gap. If ``last``
    itself isn't there any more, a compaction took it out with all before it."""
    at = next((i for i, m in enumerate(messages) if last and m.id == last), -1)
    return [_plain(m) if i <= at else m for i, m in enumerate(messages)]


def _is_thinking(block: Any) -> bool:
    if not isinstance(block, dict):
        return False
    if block.get("type") == "non_standard":  # how the newer format wraps redacted thinking
        block = block.get("value") or {}
    return block.get("type") in KINDS


def _has_thinking(message: AnyMessage) -> bool:
    content = message.content if isinstance(message, AIMessage) else None
    return isinstance(content, list) and any(_is_thinking(b) for b in content)


def _plain(message: AnyMessage) -> AnyMessage:
    if not _has_thinking(message):
        return message
    kept = [_loose(b) for b in message.content if not _is_thinking(b)]
    return message.model_copy(update={"content": kept or ""})


def refused(exc: Exception) -> bool:
    """Did the model refuse a call because of its earlier thinking?"""
    return any(said in str(exc) for said in (REFUSED, *NOT_READ))


def plain(message: AnyMessage) -> AnyMessage:
    """The message without its thinking."""
    return _plain(message)


def _loose(block: Any) -> Any:
    """OpenAI ties a tool call to the reasoning before it by the call's own id, and refuses one
    without the other. ``call_id``, which the result refers to, stays."""
    if isinstance(block, dict) and block.get("type") == "function_call":
        return {k: v for k, v in block.items() if k != "id"}
    return block
