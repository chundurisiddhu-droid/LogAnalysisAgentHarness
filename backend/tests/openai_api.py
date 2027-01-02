"""A stand-in for OpenAI's API behind an LLM proxy: Chat Completions and Responses.

It refuses what the real one refuses, as far as LUMINA can run into it: tools over Chat
Completions for the models that take them only over Responses, content that belongs to the other
API or to Claude, a tool result without its call, and reasoning that it can't decrypt
(https://developers.openai.com/api/docs/guides/reasoning,
https://learn.microsoft.com/en-us/azure/foundry/openai/how-to/reasoning). LUMINA's own client
sends the requests; only the network is taken out (``llm.transport``).
"""

import json
from typing import Any

import httpx

ONLY_RESPONSES = (
    "Function tools with reasoning_effort are not supported for {model} in /v1/chat/completions. "
    "To use function tools, use /v1/responses or set reasoning_effort to 'none'."
)
# Gemini behind the same API: https://ai.google.dev/gemini-api/docs/generate-content/thought-signatures
MISSING = (
    "Function call is missing a thought_signature in functionCall parts. This is required for "
    "tools to work correctly. status: INVALID_ARGUMENT"
)
SKIP = "skip_thought_signature_validator"
NO_SUCH_LEVEL = "Unsupported value: 'reasoning_effort' does not support '{level}' with this model."
Tool = tuple[str, dict[str, Any]]


class OpenAi:
    """Answers from a script: a text, or tools to call as (name, arguments)."""

    def __init__(self) -> None:
        self.script: list[str | list[Tool]] = []
        self.requests: list[httpx.Request] = []
        self.refused: list[str] = []
        self.only_responses = {"gpt-6.1-sol"}  # these models take tools only there
        self.only_responses_with_effort = {"gpt-5.6-sol"}  # these once an effort level is set
        self.without_level = {"gpt-6.1-sol": {"none"}}  # effort levels that a model hasn't
        self.serves_responses = True
        self.gemini = {"gemini-4-argon", "gemini-4-neon"}  # these sign their tool calls
        self.key = 1  # what reasoning is encrypted with; another one can't read it
        self.n = 0

    # -- what a test looks at --------------------------------------------------------------
    def paths(self) -> list[str]:
        return [r.url.path for r in self.requests]

    def bodies(self) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.requests]

    # -- the API ---------------------------------------------------------------------------
    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        body = json.loads(request.content)
        if request.url.path.endswith("/chat/completions"):
            error, answer = self._chat(body)
        elif request.url.path.endswith("/responses") and self.serves_responses:
            error, answer = self._responses(body)
        else:
            return httpx.Response(404, json={"error": {"message": "Resource not found"}})
        if error:
            self.refused.append(error)
            return httpx.Response(400, json={"error": {"message": error}})
        return httpx.Response(200, json=answer)

    def _step(self) -> tuple[str, list[dict[str, str]]]:
        self.n += 1
        step = self.script.pop(0) if self.script else "Nothing left in the script."
        if isinstance(step, str):
            return step, []
        return "I look.", [
            {"id": f"call_{self.n}_{i}", "name": name, "arguments": json.dumps(args)}
            for i, (name, args) in enumerate(step)
        ]

    def _chat(self, body: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        model, effort = body["model"], body.get("reasoning_effort")
        if body.get("tools") and (
            model in self.only_responses
            or (model in self.only_responses_with_effort and effort not in (None, "none"))
        ):
            return ONLY_RESPONSES.format(model=model), {}
        if effort in self.without_level.get(model, set()):
            return NO_SUCH_LEVEL.format(level=effort), {}
        open_calls: set[str] = set()
        for m in body["messages"]:
            allowed = {"text", "refusal"} if m["role"] == "assistant" else {"text", "image_url"}
            for b in m["content"] if isinstance(m.get("content"), list) else []:
                if b["type"] not in allowed or set(b) - {"type", b["type"]}:
                    return f"Invalid content for {m['role']}: {b}", {}
            open_calls |= {c["id"] for c in m.get("tool_calls") or []}
            if m["role"] == "tool" and m["tool_call_id"] not in open_calls:
                return "messages with role 'tool' must follow 'tool_calls'", {}
        if error := self._unsigned(model, body["messages"]):
            return error, {}
        text, calls = self._step()
        message: dict[str, Any] = {"role": "assistant", "content": text}
        if calls:
            message["tool_calls"] = [
                {
                    "id": c["id"],
                    "type": "function",
                    "function": {"name": c["name"], "arguments": c["arguments"]},
                }
                for c in calls
            ]
            if model in self.gemini:  # on the first of calls that go together
                signature = {"google": {"thought_signature": f"{model}-{self.key}:{self.n}"}}
                message["tool_calls"][0]["extra_content"] = signature
        return "", {
            "id": f"chatcmpl-{self.n}",
            "object": "chat.completion",
            "created": 0,
            "model": body["model"],
            "choices": [{"index": 0, "finish_reason": "stop", "message": message}],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 50, "total_tokens": 1050},
        }

    def _unsigned(self, model: str, messages: list[dict[str, Any]]) -> str:
        """Gemini looks at the tool calls since the last message of the user."""
        since = max((i for i, m in enumerate(messages) if m["role"] == "user"), default=0)
        for i, m in enumerate(messages):
            for n, call in enumerate(m.get("tool_calls") or []):
                extra = call.get("extra_content")
                if model not in self.gemini:
                    if extra:
                        return "Unknown parameter: 'messages[].tool_calls[].extra_content'."
                    continue
                signature = ((extra or {}).get("google") or {}).get("thought_signature")
                if signature and not signature.startswith((SKIP, f"{model}-{self.key}:")):
                    return "Thought signature is not valid."
                if n == 0 and i > since and not signature:
                    return MISSING
        return ""

    def _responses(self, body: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        if body.get("store") is not False:
            return "LUMINA must not leave its data with the provider", {}
        effort = (body.get("reasoning") or {}).get("effort")
        if effort in self.without_level.get(body["model"], set()):
            return NO_SUCH_LEVEL.format(level=effort), {}
        if any("name" not in t for t in body.get("tools") or []):
            return "Missing required parameter: 'tools[0].name'.", {}
        reasoning, calls = set(), {}
        for item in body["input"]:
            kind = item["type"]
            if kind == "message":
                text = "output_text" if item["role"] == "assistant" else "input_text"
                blocks = item["content"]
                for b in blocks if isinstance(blocks, list) else []:
                    if b["type"] != text:
                        return f"Invalid value: '{b['type']}'.", {}
            elif kind == "reasoning":
                if not item["encrypted_content"].startswith(f"key-{self.key}:"):
                    return (
                        f"The encrypted content for item {item['id']} could not be verified. "
                        "Reason: Encrypted content could not be decrypted or parsed."
                    ), {}
                reasoning.add(item["id"])
            elif kind == "function_call":
                needed = str(item.get("id") or "").replace("fc_", "rs_")
                if needed and needed not in reasoning:
                    return (
                        f"Item '{item['id']}' of type 'function_call' was provided without its "
                        f"required 'reasoning' item: '{needed}'."
                    ), {}
                calls[item["call_id"]] = item
            elif kind == "function_call_output":
                if item["call_id"] not in calls:
                    return f"No tool call found for {item['call_id']}.", {}
            else:
                return f"Invalid value: '{kind}'.", {}
        text, now = self._step()
        thought = {
            "type": "reasoning",
            "id": f"rs_{self.n}",
            "summary": [],
            "encrypted_content": f"key-{self.key}:{self.n}",
        }
        said = {
            "type": "message",
            "id": f"msg_{self.n}",
            "role": "assistant",
            "status": "completed",
            "content": [{"type": "output_text", "text": text, "annotations": []}],
        }
        output = [thought, said] + [
            {
                "type": "function_call",
                "id": f"fc_{self.n}",
                "call_id": c["id"],
                "name": c["name"],
                "arguments": c["arguments"],
                "status": "completed",
            }
            for c in now
        ]
        return "", {
            "id": f"resp_{self.n}",
            "object": "response",
            "created_at": 0,
            "status": "completed",
            "error": None,
            "incomplete_details": None,
            "instructions": None,
            "metadata": {},
            "model": body["model"],
            "output": output,
            "parallel_tool_calls": True,
            "tool_choice": "auto",
            "tools": [],
            "temperature": None,
            "top_p": None,
            "usage": {
                "input_tokens": 1000,
                "input_tokens_details": {"cached_tokens": 600},
                "output_tokens": 50,
                "output_tokens_details": {"reasoning_tokens": 20},
                "total_tokens": 1050,
                "cost": 0.02,
            },
        }
