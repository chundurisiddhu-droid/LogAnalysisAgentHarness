"""The demo model: scripted steps that use the real tools, without an LLM.

Like the demo tracker, it lets anyone try the whole investigation page before the LLM
proxy is set up: it writes a plan, looks at the inputs, groups the errors, reads around
the first one, asks one question (in the UI), keeps notes and replies. It reports made-up
token counts and a made-up cost, so the cost panel moves. It finds nothing a person
couldn't, and every reply says it is the demo.
"""

import json
import re
from decimal import Decimal
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from lumina.harness.llm import PROVIDER

PRICE_PER_1K_IN = Decimal("0.0025")
PRICE_PER_1K_OUT = Decimal("0.01")
_LOC = re.compile(r"\((/inputs/[^()\s]+):(\d+)\)")


def _call(name: str, args: dict[str, Any], n: int) -> dict[str, Any]:
    return {"name": name, "args": args, "id": f"demo-{n}-{name}", "type": "tool_call"}


class DemoModel(BaseChatModel):
    model_name: str = "Demo model"
    tool_names: list[str] = []

    @property
    def _llm_type(self) -> str:
        return "lumina-demo"

    def _get_ls_params(self, stop: list[str] | None = None, **kwargs: Any) -> Any:
        params = super()._get_ls_params(stop=stop, **kwargs)
        params["ls_provider"] = PROVIDER
        return params

    def bind_tools(self, tools: Any, **kwargs: Any) -> "DemoModel":  # type: ignore[override]
        names = []
        for t in tools:
            name = getattr(t, "name", None) or (t.get("name") if isinstance(t, dict) else None)
            if name is None and isinstance(t, dict):
                name = (t.get("function") or {}).get("name")
            if name:
                names.append(name)
        return self.model_copy(update={"tool_names": names})

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        reply = self._next(messages)
        text_in = sum(len(str(m.content)) for m in messages)
        text_out = len(str(reply.content)) + len(json.dumps([c["args"] for c in reply.tool_calls]))
        tokens_in, tokens_out = max(1, text_in // 4), max(1, text_out // 4)
        reply.usage_metadata = {
            "input_tokens": tokens_in,
            "output_tokens": tokens_out,
            "total_tokens": tokens_in + tokens_out,
        }
        cost = (PRICE_PER_1K_IN * tokens_in + PRICE_PER_1K_OUT * tokens_out) / 1000
        reply.response_metadata = {"lumina_cost": str(cost.quantize(Decimal("0.000001")))}
        return ChatResult(generations=[ChatGeneration(message=reply)])

    def _next(self, messages: list[BaseMessage]) -> AIMessage:
        # Only this turn's part of the conversation decides the next step.
        last_human = max(
            (i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=0
        )
        human = str(messages[last_human].content) if messages else ""
        turn = messages[last_human + 1 :]
        done = {c["name"] for m in turn if isinstance(m, AIMessage) for c in m.tool_calls}
        results = {m.name: str(m.content) for m in turn if isinstance(m, ToolMessage) and m.name}
        n = len(turn)
        first_turn = "## Bug description" in human or "Start the investigation" in human

        if not first_turn:
            return self._follow_up(human, done, results, n)
        if "write_todos" not in done:
            plan = [
                {"content": "List the inputs and their time ranges", "status": "in_progress"},
                {"content": "Group the warnings and errors", "status": "pending"},
                {"content": "Read around the first error", "status": "pending"},
                {"content": "Write notes", "status": "pending"},
                {"content": "Reply with what was found", "status": "pending"},
            ]
            return AIMessage(
                content="Demo model: starting with a plan and the list of inputs.",
                tool_calls=[
                    _call("write_todos", {"todos": plan}, n),
                    _call("log_inventory", {}, n),
                ],
            )
        if "error_groups" not in done:
            return AIMessage(
                content="",
                tool_calls=[_call("error_groups", {"min_level": "E", "top": 10}, n)],
            )
        if "log_lines" not in done:
            m = _LOC.search(results.get("error_groups", ""))
            if m:
                line = int(m.group(2))
                return AIMessage(
                    content="",
                    tool_calls=[
                        _call(
                            "log_lines",
                            {
                                "file": m.group(1),
                                "first_line": max(1, line - 5),
                                "last_line": line + 5,
                            },
                            n,
                        )
                    ],
                )
            done.add("log_lines")
        if "ask_user" in self.tool_names and "ask_user" not in done:
            q = {
                "text": "Does the problem happen every time, or only sometimes?",
                "why": "A problem that happens every time points to a fixed condition; "
                "one that happens sometimes points to timing or state.",
                "options": ["Every time", "Sometimes", "Don't know"],
                "multi_select": False,
                "allow_text": True,
                "assumption": "Sometimes",
            }
            return AIMessage(content="", tool_calls=[_call("ask_user", {"questions": [q]}, n)])
        if "write_file" not in done:
            groups = results.get("error_groups", "No error groups.")
            lines = results.get("log_lines", "")
            answer = results.get("ask_user", "No question was asked (not a UI turn).")
            findings = (
                "# Findings (demo model)\n\n"
                "The demo model only collects material; it doesn't reason about it.\n\n"
                "## Most frequent errors\n\n```\n" + groups[:3000] + "\n```\n\n"
                "## Around the first one\n\n```\n" + lines[:3000] + "\n```\n\n"
                "## Answers\n\n" + answer + "\n"
            )
            return AIMessage(
                content="",
                tool_calls=[
                    _call(
                        "write_file", {"file_path": "/notes/findings.md", "content": findings}, n
                    ),
                    _call(
                        "write_todos",
                        {
                            "todos": [
                                {
                                    "content": "List the inputs and their time ranges",
                                    "status": "completed",
                                },
                                {"content": "Group the warnings and errors", "status": "completed"},
                                {"content": "Read around the first error", "status": "completed"},
                                {"content": "Write notes", "status": "completed"},
                                {"content": "Reply with what was found", "status": "completed"},
                            ]
                        },
                        n,
                    ),
                ],
            )
        first = _LOC.search(results.get("error_groups", ""))
        where = (
            f" The most frequent error first appears at {first.group(1)}:{first.group(2)}."
            if first
            else ""
        )
        return AIMessage(
            content=(
                "**Demo model, no LLM.** I listed the inputs, grouped the errors and read around "
                f"the first one.{where} My notes are in /notes/findings.md.\n\n"
                "Label: **Hypothesis**. A real model would now build the expected path, place "
                "the failure fence and try to disprove its own explanation. Choose a model behind "
                "the LLM proxy for a real investigation."
            )
        )

    def _follow_up(self, human: str, done: set[str], results: dict[str, str], n: int) -> AIMessage:
        if "read_file" not in done:
            return AIMessage(
                content="",
                tool_calls=[_call("read_file", {"file_path": "/notes/findings.md"}, n)],
            )
        asked = human.split("wrote:", 1)[-1].strip()[:200]
        return AIMessage(
            content=(
                f"**Demo model, no LLM.** You wrote: “{asked}”. I re-read my notes "
                "(/notes/findings.md); a real model would now follow your message with new "
                "searches and update the notes."
            )
        )
