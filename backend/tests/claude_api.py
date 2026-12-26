"""A stand-in for Anthropic's Messages API that checks thinking blocks as the real one does.

On Claude's newer models every thinking block is tied to what came before it: the system
prompt, the tools and all earlier messages. A request that sends a block back after one of
them changed gets a 400 error
(https://platform.claude.com/docs/en/build-with-claude/preserved-thinking/prefix-checks).
``Claude`` is LangChain's own client for that API with the network taken out, so a test sees the
requests as they would be sent.
"""

import json
from types import SimpleNamespace
from typing import Any, ClassVar

import anthropic
import httpx2
from anthropic.types import Message
from langchain_anthropic import ChatAnthropic

from lumina.harness import llm

REFUSED = (
    "messages.{message}.content.{block}: Invalid `signature` in `thinking` block. The block is "
    "bound to a different conversation. Remove the block, or set "
    '`thinking.block_binding.prefix_mismatch_behavior` to "drop_block". That setting requires '
    "the `thinking-binding-controls-2026-08-01` value in the `anthropic-beta` header. {what}"
)
THINKING = ("thinking", "redacted_thinking")


def _blocks(content: Any) -> list[dict[str, Any]]:
    """What is compared: no cache markers, and a text is the same as one text block."""
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    out = [{k: v for k, v in b.items() if k != "cache_control"} for b in content or []]
    for b in out:
        if b["type"] == "tool_result":
            b["content"] = _blocks(b.get("content"))
    return out


def _before(payload: dict[str, Any], message: int, block: int) -> dict[str, Any]:
    """What a thinking block at this place is tied to."""
    said: list[Any] = []
    thought = ""
    for i, m in enumerate(payload["messages"][: message + 1]):
        for j, b in enumerate(_blocks(m["content"])):
            if i == message and j >= block:
                break
            if b["type"] in THINKING:
                thought = b.get("signature") or b.get("data")
            else:
                said.append([m["role"], b])
    tools = [{k: v for k, v in t.items() if k != "cache_control"} for t in payload["tools"]]
    return {
        "system": _blocks(payload.get("system")),
        "tools": sorted(tools, key=lambda t: t["name"]),
        "messages": said,
        "thinking": thought,
    }


class Claude(ChatAnthropic):
    """Answers from a script: a list of content blocks (a thinking block comes first by itself),
    a function that makes one from the request, or an exception."""

    script: ClassVar[list[Any]] = []
    requests: ClassVar[list[dict[str, Any]]] = []
    refused: ClassVar[list[str]] = []
    tied: ClassVar[dict[str, dict[str, Any]]] = {}

    def _get_ls_params(self, stop=None, **kwargs):  # noqa: ANN001, ANN003, ANN202
        return {**super()._get_ls_params(stop=stop, **kwargs), "ls_provider": llm.PROVIDER}

    def _create(self, payload: dict[str, Any]) -> Any:
        payload = json.loads(json.dumps(payload, default=str))
        for i, m in enumerate(payload["messages"]):
            for j, b in enumerate(_blocks(m["content"])):
                if b["type"] not in THINKING:
                    continue
                then, now = Claude.tied[b.get("signature") or b["data"]], _before(payload, i, j)
                if changed := [k for k in then if then[k] != now[k]]:
                    self._refuse(i, j, changed)
        Claude.requests.append(payload)
        step = Claude.script.pop(0) if Claude.script else "Nothing left in the script."
        if callable(step):
            step = step(payload)
        if isinstance(step, Exception):
            raise step
        content = [{"type": "text", "text": step}] if isinstance(step, str) else step
        signature = f"signature-{len(Claude.tied) + 1}"
        Claude.tied[signature] = _before(payload, len(payload["messages"]), 0)
        thinking = {"type": "thinking", "thinking": "", "signature": signature}
        answer = Message.model_validate(
            {
                "id": f"msg_{len(Claude.tied)}",
                "type": "message",
                "role": "assistant",
                "model": payload["model"],
                "content": [thinking, *content],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 1000, "output_tokens": 50},
            }
        )
        return SimpleNamespace(parse=lambda: answer)

    def _refuse(self, message: int, block: int, changed: list[str]) -> None:
        text = REFUSED.format(message=message, block=block, what=f"Changed: {', '.join(changed)}.")
        Claude.refused.append(text)
        request = httpx2.Request("POST", "https://proxy.example/anthropic/v1/messages")
        raise anthropic.BadRequestError(
            text,
            response=httpx2.Response(400, request=request),
            body={"type": "error", "error": {"type": "invalid_request_error", "message": text}},
        )
