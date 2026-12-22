"""The harness middleware: numbers tool calls and puts the number on every result, records
the trace, tokens and cost, keeps every full tool result, shortens big ones, has the
decision model check them, and stops a turn that was cancelled.

It wraps every model call and every tool call of the agent (Deep Agents builds on
LangChain's agent middleware). Sub-agents get the same middleware, with their own
``agent_name``, so their calls show in the trace under their name.
"""

import logging
import sqlite3
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.errors import GraphBubbleUp
from langgraph.types import Command
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from lumina.harness import llm, output, trace
from lumina.harness.config import HarnessConfig
from lumina.harness.decision import Decider
from lumina.harness.logindex import LogQueryError
from lumina.harness.tools import ToolContext, undecodable
from lumina.models import Turn

log = logging.getLogger("lumina.harness")

NOTE_TOOLS = {"write_file", "edit_file"}
REPORT_DRAFT_TOOLS = {"report_fill_section", "report_clear_section"}
# How to get less from a tool that has no preview of its own.
NARROW = {
    "grep": "a longer text, or a narrower path or glob",
    "glob": "a narrower pattern or path",
    "ls": "a folder further down",
    "run_python": "print less, and write big results to files in $LUMINA_OUT",
    "fault_tree_view": "one event's branch",
}
MEDIA_ERROR = (
    "Error: this is an image or another media file, too big for LUMINA to show you. Nothing in "
    "it counts as checked: ask the engineers what it shows, or list it under gaps."
)


class TurnCancelled(Exception):
    def __init__(self, by: str) -> None:
        super().__init__(f"Cancelled by {by}")
        self.by = by


@dataclass
class TurnState:
    """What the middleware knows about the running turn."""

    sessions: sessionmaker[Session]
    investigation_id: uuid.UUID
    turn_id: int
    model_name: str
    root: Any
    harness: HarnessConfig
    tools: ToolContext
    # A call that paused on ask_user and now resumes: (tool_call_id, number).
    resumed_call: tuple[str, int] | None = None
    # The ask_user call that paused this turn, for the question card.
    asked: tuple[str, int, list[dict[str, Any]]] | None = None
    # True until the turn's first model call (compaction checks the context then).
    turn_start: bool = True
    # The decision model, which checks tool results before the agent gets them.
    decider: Decider | None = None
    _cancelled_by: str | None = None
    _plan: list[Any] = field(default_factory=list)

    def check_cancel(self) -> None:
        """Stop if someone pressed Cancel (checked before every model and tool call)."""
        if self._cancelled_by is None:
            with self.sessions() as db:
                self._cancelled_by = db.scalar(
                    select(Turn.cancel_requested_by).where(Turn.id == self.turn_id)
                )
        if self._cancelled_by:
            raise TurnCancelled(self._cancelled_by)

    def event(self, kind: str, data: dict[str, Any]) -> None:
        trace.record(self.sessions, self.investigation_id, self.turn_id, kind, data)


def _usage(message: AIMessage) -> tuple[int, int, int, int]:
    usage = message.usage_metadata or {}
    details_in = usage.get("input_token_details") or {}
    details_out = usage.get("output_token_details") or {}
    return (
        int(usage.get("input_tokens") or 0),
        int(details_in.get("cache_read") or 0),
        int(usage.get("output_tokens") or 0),
        int(details_out.get("reasoning") or 0),
    )


def _text(message: AIMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    parts = []
    for block in content or []:
        if isinstance(block, str):
            parts.append(block)
        elif isinstance(block, dict) and block.get("type") == "text":
            parts.append(str(block.get("text", "")))
    return "".join(parts)


def record_call(
    st: "TurnState",
    agent_name: str,
    message: AIMessage,
    ms: int,
    model_name: str | None = None,
    text: str | None = None,
) -> None:
    """Store one model call: tokens, cost (from the response or the proxy), duration.
    ``text`` replaces the message's own text in the trace."""
    reported = (message.response_metadata or {}).get("lumina_cost")
    cost: Decimal | None = Decimal(str(reported)) if reported is not None else llm.take_cost()
    tokens_in, cached, tokens_out, reasoning = _usage(message)
    trace.record_model_call(
        st.sessions,
        st.investigation_id,
        st.turn_id,
        agent_name=agent_name,
        model_name=model_name or st.model_name,
        input_tokens=tokens_in,
        cached_tokens=cached,
        output_tokens=tokens_out,
        reasoning_tokens=reasoning,
        cost=cost,
        duration_ms=ms,
        text=_text(message) if text is None else text,
        tool_calls=[c["name"] for c in message.tool_calls],
    )


def record_failed_call(
    st: "TurnState", agent_name: str, exc: Exception, ms: int, model_name: str | None = None
) -> None:
    """Trace and log a model call that got no answer (its retries included in the time)."""
    model = model_name or st.model_name
    data: dict[str, Any] = {
        "agent": agent_name,
        "model": model,
        "ms": ms,
        "error": f"{type(exc).__name__}: {exc}"[:2000],
        "status": getattr(exc, "status_code", None),
        "proxy_request": getattr(exc, "request_id", None),
    }
    status = f", HTTP {data['status']}" if data["status"] else ""
    proxy = f", proxy request {data['proxy_request']}" if data["proxy_request"] else ""
    log.warning(
        "Model call failed after %s ms (model %s, agent %s%s%s): %s",
        ms,
        model,
        agent_name,
        status,
        proxy,
        data["error"],
    )
    st.event("model_call_failed", data)


def record_refused(st: "TurnState", call: dict[str, Any], text: str, agent_name: str) -> int:
    """Number and trace a tool call that LUMINA answered without running it; the number."""
    call_id, name, args = call.get("id") or "", call.get("name") or "?", call.get("args") or {}
    st.check_cancel()
    number = trace.next_tool_number(st.sessions, st.investigation_id)
    st.tools.numbers[call_id] = number
    st.event(
        "tool_call", {"n": number, "name": name, "args": trace.short(args), "agent": agent_name}
    )
    st.event(
        "tool_result",
        {
            "n": number,
            "name": name,
            "ms": 0,
            "chars": len(text),
            "tokens": output.estimate_tokens(text),
            "preview": text[:2000],
            "error": True,
        },
    )
    return number


class LuminaTrace(AgentMiddleware):
    name = "LuminaTrace"

    def __init__(
        self, state: TurnState, agent_name: str = "main", model_name: str | None = None
    ) -> None:
        super().__init__()
        self.state = state
        self.agent_name = agent_name
        self.model_name = model_name  # a sub-agent's own model, else the turn's

    # ---- model calls ----------------------------------------------------------------

    def wrap_model_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        st = self.state
        st.check_cancel()
        llm.take_cost()  # forget anything left from an earlier call in this thread
        started = time.monotonic()
        try:
            response = handler(request)
        except Exception as exc:
            ms = int((time.monotonic() - started) * 1000)
            record_failed_call(st, self.agent_name, exc, ms, self.model_name)
            raise
        ms = int((time.monotonic() - started) * 1000)
        result = getattr(response, "result", None) or []
        if not result and hasattr(response, "model_response"):  # ExtendedModelResponse
            result = getattr(response.model_response, "result", None) or []
        message = next((m for m in result if isinstance(m, AIMessage)), None)
        if message is not None:
            record_call(st, self.agent_name, message, ms, self.model_name)
        return response

    # ---- tool calls -----------------------------------------------------------------

    def wrap_tool_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        st = self.state
        call = request.tool_call
        call_id, name, args = call.get("id") or "", call.get("name") or "?", call.get("args") or {}
        resumed = st.resumed_call is not None and st.resumed_call[0] == call_id
        if resumed:
            number = st.resumed_call[1]  # type: ignore[index]
        else:
            st.check_cancel()
            number = trace.next_tool_number(st.sessions, st.investigation_id)
            st.event(
                "tool_call",
                {"n": number, "name": name, "args": trace.short(args), "agent": self.agent_name},
            )
        st.tools.numbers[call_id] = number
        if name == "ask_user":
            st.asked = (call_id, number, [])
        started = time.monotonic()
        try:
            result = handler(request)
        except GraphBubbleUp:
            raise  # ask_user paused the turn; the runner shows the question
        except TurnCancelled:
            raise
        except Exception as exc:  # a tool failed: the agent sees the error and can go on
            log.exception("Tool %s crashed (call #%s, agent %s)", name, number, self.agent_name)
            result = ToolMessage(
                content=f"Error: {type(exc).__name__}: {exc}", tool_call_id=call_id, name=name
            )
        ms = int((time.monotonic() - started) * 1000)
        return self._after_tool(number, name, args, result, ms, getattr(request, "state", None))

    def _after_tool(
        self, number: int, name: str, args: dict[str, Any], result: Any, ms: int, state: Any
    ) -> Any:
        st = self.state
        message = result
        if isinstance(result, Command):
            update = result.update if isinstance(result.update, dict) else {}
            msgs = update.get("messages") or []
            message = next((m for m in msgs if isinstance(m, ToolMessage)), None)
            if name == "write_todos" and isinstance(update.get("todos"), list):
                st.event("plan", {"n": number, "todos": update["todos"]})
        if not isinstance(message, ToolMessage):
            st.event(
                "tool_result", {"n": number, "name": name, "ms": ms, "preview": "", "chars": 0}
            )
            return result

        media: list[Any] | None = None
        if isinstance(message.content, str):
            content = message.content
            if name == "read_file" and "codec can't decode" in content[:1000]:
                content = self._undecodable(args)
        else:  # read_file on an image: blocks, not text
            content = str(message.content)
            if output.estimate_tokens(content) <= st.harness.large_output_tokens:
                media = list(message.content)
            else:
                content = MEDIA_ERROR
        if not output.result_path(st.root, number).exists():
            # Keep every full result with the investigation (read-only for the agent); a
            # big one reaches the agent only as a preview.
            if name == "read_file":
                path = str(args.get("file_path") or args.get("path") or "")
                content = output.fit_read(st.root, number, content, path, st.harness)
            else:
                content = output.fit(
                    st.root, number, content, st.harness, narrow=NARROW.get(name, "")
                )
        error = content.startswith("Error") or getattr(message, "status", "") == "error"
        event = {
            "n": number,
            "name": name,
            "ms": ms,
            "chars": len(content),
            "tokens": output.estimate_tokens(content),
            "preview": content[:2000],
            "error": error,
            "file": f"/{output.RESULTS_DIR}/{number}.txt",
        }
        seen = content
        if st.decider is not None and not error:
            st.decider.note_read(name, args)
            facts, fatal = st.tools.about.pop(number, ("", False))
            checked = st.decider.check(
                number=number,
                name=name,
                args=args,
                agent=self.agent_name,
                shown=content,
                state=state if isinstance(state, dict) else {},
                facts=facts,
                fatal=fatal,
            )
            if checked is not None:
                # chars, tokens and preview stay those of the result itself, for the trace.
                event["check"] = checked.event(st.decider.setup.mode, st.decider.setup.model_name)
                if checked.note is not None:
                    seen = checked.note
        # The number comes last, on the message alone: the saved file, the trace and the
        # decision model have it already.
        if media is not None and seen is content:
            message.content = [{"type": "text", "text": output.numbered(number, "")}, *media]
        else:
            message.content = output.numbered(number, seen)
        st.event("tool_result", event)
        if name in NOTE_TOOLS and not error:
            path = str(args.get("file_path") or args.get("path") or "")
            if path.startswith("/notes/"):
                st.event("notes", {"n": number, "path": path})
        if name in REPORT_DRAFT_TOOLS and not error:
            st.event("notes", {"n": number, "path": "/notes/report-draft.json"})
        if name == "read_file" and not error:
            path = str(args.get("file_path") or args.get("path") or "")
            if path.startswith("/skills/") and path.endswith("/SKILL.md"):
                # Admins see which skills the agent opens (docs/09).
                st.event("skill", {"n": number, "path": path, "agent": self.agent_name})
        return result

    def _undecodable(self, args: dict[str, Any]) -> str:
        """What to say when read_file could not decode a file: which kind it is, and what to
        do about it."""
        path = str(args.get("file_path") or args.get("path") or "")
        try:
            kinds = {f.path: f.kind for f in self.state.tools.index.files()}
        except (LogQueryError, sqlite3.Error):
            kinds = {}
        return undecodable(path, kinds.get(path))
