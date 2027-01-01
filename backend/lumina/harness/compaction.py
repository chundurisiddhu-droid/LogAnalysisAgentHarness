"""Context compaction (phase 6, docs/09 "Context compaction").

LUMINA's own compaction replaces Deep Agents' default summarisation (same middleware name,
so it takes that slot). Compaction removes things from the context, never from the
investigation: the full transcript goes to ``/history/compaction-N.md`` and every full
tool result is already in ``/history/tool-results/``.

1. Soft limit reached: the agent is told to save its notes and call ``compact_context``.
   Until it does, only note tools work, so the context stops growing.
2. It calls ``compact_context(handoff)``: the next model call starts from a new context.
3. Not done after the grace calls, or the hard limit is hit: LUMINA compacts anyway, after
   one model call that adds what the notes miss from the stretch since they were saved.
4. A turn that starts over the soft limit compacts before it does any work.

The new context holds the inputs, every engineer message and answer word for word, the
notes, the log lines the findings cite (copied from the files), a ledger of every tool
call and a coverage map (both from the trace, no model involved), the plan, the hand-off
and a notice. Nothing is changed in the stored conversation: like Deep Agents, LUMINA keeps
a private record of where the context starts and builds each model call from it.
"""

import json
import re
import time
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any, NotRequired

from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import AgentState, ExtendedModelResponse, PrivateStateAttr
from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.messages.utils import count_tokens_approximately
from langchain_core.tools import InjectedToolCallId, tool
from langgraph.types import Command
from sqlalchemy import select

from lumina.harness import good_run, output
from lumina.harness.middleware import (
    TurnState,
    _text,
    record_call,
    record_failed_call,
    record_refused,
)
from lumina.models import Event
from lumina.reports.checks import LINE_REF, EvidenceReader

COMPACTION_KEY = "_lumina_compaction"  # the last compaction: where the context starts
# Soft limit reached: {"calls": n, "tokens": t, "notices": [[id of the message before it, text]]}
DUE_KEY = "_lumina_compaction_due"
NOW_KEY = "_lumina_compact_now"  # compact_context was called: {"handoff": "..."}

# While compaction is due, only these work (the notes, the plan, reading).
ALLOWED_WHILE_DUE = frozenset(
    {
        "read_file",
        "write_file",
        "edit_file",
        "ls",
        "write_todos",
        "compact_context",
        "report_fill_section",
        "report_clear_section",
    }
)
NOTE_WRITERS = frozenset({"write_file", "edit_file", "report_fill_section", "report_clear_section"})
MAX_LEDGER_LINES = 250
MAX_PINNED = 150
MAX_SAVE_CHARS = 240_000


class CompactionState(AgentState):
    _lumina_compaction: Annotated[NotRequired[dict[str, Any] | None], PrivateStateAttr]
    _lumina_compaction_due: Annotated[NotRequired[dict[str, Any] | None], PrivateStateAttr]
    _lumina_compact_now: Annotated[NotRequired[dict[str, Any] | None], PrivateStateAttr]


DUE_NOTICE = """[LUMINA] Your context is at about {tokens:,} tokens; the limit is {soft:,}. \
It will be compacted: older messages and tool results leave your context (they stay in \
/history/). Now save everything you need in /notes/: findings with their evidence \
(path:line or #n), hypotheses and why, progress and next steps. Then call \
compact_context(handoff="where you are and what you do next"). Until then only the note \
tools, read_file and compact_context work. If you don't call it within {left} more model \
calls, LUMINA compacts anyway."""

SAVE_NOTES_PROMPT = """You keep the notes of LUMINA, a software bug investigator, complete. \
The agent's context is about to be compacted, and what isn't in its notes will leave its \
context. Below are the notes and the part of the investigation since they were last saved. \
Write only what is missing from the notes: facts with their evidence exactly as cited \
(/inputs/<file>:<line> or #<tool call number>), hypotheses with their label (Confirmed, \
Hypothesis, Ruled out) and why, what was done and what is next. Don't repeat what the \
notes already say. Never add a confidence score.

Answer with blocks like this, one per note file that needs additions (only these files):
=== /notes/findings.md ===
<lines to add>
=== /notes/hypotheses.md ===
<lines to add>
=== /notes/progress.md ===
<lines to add>
=== /notes/questions.md ===
<lines to add>
If nothing is missing, answer: NOTHING MISSING"""

NOTE_FILES = (
    "/notes/findings.md",
    "/notes/hypotheses.md",
    "/notes/progress.md",
    "/notes/questions.md",
)


# -- the effective context -----------------------------------------------------------------
def _start(messages: list[AnyMessage], event: dict[str, Any]) -> int:
    """Where the context starts in the stored messages (found by message id, as messages
    can be patched in earlier places)."""
    ids = [getattr(m, "id", None) for m in messages]
    first = event.get("first_kept_id")
    if first and first in ids:
        return ids.index(first)
    last = event.get("last_cut_id")
    if last and last in ids:
        return ids.index(last) + 1
    return min(int(event.get("cutoff_index") or 0), len(messages))


def effective(messages: list[AnyMessage], event: dict[str, Any] | None) -> list[AnyMessage]:
    if not event:
        return list(messages)
    return [event["context"], *messages[_start(messages, event) :]]


def estimate(messages: list[AnyMessage], system: Any = None, tools: Any = None) -> int:
    """The context size: the usage the endpoint reported for the last model call, plus an
    estimate for what came after it; without a reported call, an estimate of it all."""
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        usage = getattr(m, "usage_metadata", None) or {}
        if isinstance(m, AIMessage) and usage.get("input_tokens"):
            base = int(usage.get("input_tokens") or 0) + int(usage.get("output_tokens") or 0)
            return base + (
                count_tokens_approximately(messages[i + 1 :]) if i + 1 < len(messages) else 0
            )
    extra = [system] if isinstance(system, SystemMessage) else []
    total = count_tokens_approximately([*extra, *messages])
    if tools:
        total += sum(len(json.dumps(getattr(t, "args", {}), default=str)) // 4 for t in tools)
    return total


# -- the middleware ------------------------------------------------------------------------
class LuminaCompaction(AgentMiddleware):
    """Replaces Deep Agents' ``SummarizationMiddleware`` in the main agent."""

    name = "SummarizationMiddleware"
    state_schema = CompactionState

    def __init__(self, st: TurnState, *, soft: int, hard: int, grace: int) -> None:
        super().__init__()
        self.st = st
        self.soft = soft
        self.hard = max(hard, soft)
        self.grace = grace

        @tool
        def compact_context(
            handoff: str, tool_call_id: Annotated[str, InjectedToolCallId] = ""
        ) -> Command:
            """Compact your context once your notes are saved.

            Older messages and tool results leave your context (they stay in /history/);
            you go on from your notes, a ledger of every tool call, the plan and this
            hand-off.

            Args:
                handoff: A few lines: where you are and what you do next.
            """
            return Command(
                update={
                    NOW_KEY: {"handoff": handoff.strip()},
                    "messages": [
                        ToolMessage(
                            "Compaction starts with your next step.",
                            tool_call_id=tool_call_id,
                            name="compact_context",
                        )
                    ],
                }
            )

        self.tools = [compact_context]

    # ---- model calls ---------------------------------------------------------------

    def wrap_model_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        state = request.state
        event = state.get(COMPACTION_KEY)
        messages = effective(list(request.messages), event)
        tokens = estimate(messages, request.system_message, request.tools)
        due = state.get(DUE_KEY)
        now = state.get(NOW_KEY)
        first = self.st.turn_start
        self.st.turn_start = False
        if not any(isinstance(m, AIMessage) for m in messages):
            # Nothing to compact yet (the first call of an investigation, or just after a
            # compaction that kept only the new message).
            return handler(request.override(messages=messages))

        # What people just wrote stays the last thing the agent reads.
        keep = _new_messages(messages)
        if now is not None:
            return self._compact(
                request, handler, messages, tokens, "agent", now.get("handoff"), due, keep
            )
        if first and tokens >= self.soft and keep:
            # A new turn over the soft limit: compact before any work is in flight.
            return self._compact(request, handler, messages, tokens, "turn start", None, due, keep)
        update: dict[str, Any] = {}
        if due is not None:
            calls = int(due.get("calls") or 0) + 1
            if calls > self.grace or tokens >= self.hard:
                return self._compact(request, handler, messages, tokens, "hard", None, due, keep)
            due = {**due, "calls": calls, "tokens": tokens}
            update[DUE_KEY] = due
        elif tokens >= self.soft:
            if tokens >= self.hard:
                return self._compact(request, handler, messages, tokens, "hard", None, None, keep)
            due = {"calls": 1, "tokens": tokens}
            update[DUE_KEY] = due
            self.st.event(
                "compaction_due",
                {"tokens": tokens, "soft": self.soft, "hard": self.hard, "grace": self.grace},
            )
        if due is not None:
            left = max(self.grace - int(due["calls"]), 0)
            text = DUE_NOTICE.format(tokens=tokens, soft=self.soft, left=left)
            due["notices"] = [*(due.get("notices") or []), [messages[-1].id, text]]
            messages = _with_notices(messages, due["notices"])
        response = handler(request.override(messages=messages))
        return _with_update(response, update)

    # ---- tool calls ----------------------------------------------------------------

    def wrap_tool_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        state = getattr(request, "state", None) or {}
        call = request.tool_call
        name = call.get("name") or ""
        if state.get(DUE_KEY) is not None and name not in ALLOWED_WHILE_DUE:
            text = (
                "Error: compaction is due. Save your notes first (write_file or edit_file "
                f"under /notes/), then call compact_context(handoff=...). {name} works again "
                "after that."
            )
            number = record_refused(self.st, call, text, "main")
            return ToolMessage(
                content=output.numbered(number, text),
                tool_call_id=call.get("id") or "",
                name=name,
                status="error",
            )
        return handler(request)

    # ---- compaction ----------------------------------------------------------------

    def _compact(
        self,
        request: Any,
        handler: Callable[[Any], Any],
        messages: list[AnyMessage],
        tokens: int,
        kind: str,
        handoff: str | None,
        due: dict[str, Any] | None,
        keep: int = 0,
    ) -> Any:
        st = self.st
        state = request.state
        stored: list[AnyMessage] = list(state.get("messages") or request.messages)
        previous = state.get(COMPACTION_KEY) or {}
        number = int(previous.get("number") or 0) + 1
        root: Path = st.root
        tail = messages[len(messages) - keep :] if keep else []
        body = messages[: len(messages) - keep] if keep else messages

        notes_added: list[str] = []
        if kind != "agent":
            notes_added = self._save_notes(request, body, number)

        history = root / "history" / f"compaction-{number}.md"
        history.parent.mkdir(parents=True, exist_ok=True)
        history.write_text(transcript(body, number, kind), encoding="utf-8")

        if not handoff:
            last = next(
                (_text(m) for m in reversed(body) if isinstance(m, AIMessage) and _text(m).strip()),
                "",
            )
            handoff = (
                f"(Compacted by LUMINA; your last message was:)\n{last.strip()}" if last else ""
            )
        context = HumanMessage(
            content=build_context(
                st,
                stored[: len(stored) - keep] if keep else stored,
                number=number,
                kind=kind,
                todos=state.get("todos") or [],
                handoff=handoff or "",
            ),
            id=f"lumina-compaction-{number}",
        )
        cut = len(stored) - keep
        new_event = {
            "number": number,
            "cutoff_index": cut,
            "first_kept_id": getattr(stored[cut], "id", None)
            if keep and cut < len(stored)
            else None,
            "last_cut_id": getattr(stored[cut - 1], "id", None) if cut > 0 else None,
            "context": context,
            "kind": kind,
        }
        new_messages = [context, *tail]
        after = estimate(new_messages, request.system_message, request.tools)
        st.event(
            "compaction",
            {
                "number": number,
                "kind": kind,
                "before": tokens,
                "after": after,
                "soft": self.soft,
                "notes_added": notes_added,
                "calls_used": int((due or {}).get("calls") or 0),
                "grace": self.grace,
                "file": f"/history/compaction-{number}.md",
            },
        )
        response = handler(request.override(messages=new_messages))
        return _with_update(response, {COMPACTION_KEY: new_event, DUE_KEY: None, NOW_KEY: None})

    def _save_notes(self, request: Any, messages: list[AnyMessage], number: int) -> list[str]:
        """One model call that adds to the notes what the stretch since they were last
        saved found. Returns the note files it added to."""
        since = _since_notes(messages)
        if not any(isinstance(m, ToolMessage) for m in since):
            return []
        st = self.st
        notes = _read_notes(st.root, NOTE_FILES)
        text = transcript(since, number, "since the notes were saved")
        if len(text) > MAX_SAVE_CHARS:
            text = "… (earlier part cut)\n" + text[-MAX_SAVE_CHARS:]
        ask = HumanMessage(
            content=f"# The notes now\n\n{notes or '(no notes yet)'}\n\n"
            f"# Since the notes were last saved\n\n{text}"
        )
        st.check_cancel()
        started = time.monotonic()
        try:
            answer = request.model.invoke([SystemMessage(content=SAVE_NOTES_PROMPT), ask])
        except Exception as exc:  # compaction still happens; the transcript is kept
            record_failed_call(st, "compaction", exc, int((time.monotonic() - started) * 1000))
            st.event("status", {"text": f"Saving the notes before compaction failed: {exc}"})
            return []
        if isinstance(answer, AIMessage):
            record_call(st, "compaction", answer, int((time.monotonic() - started) * 1000))
        reply = _text(answer) if isinstance(answer, AIMessage) else str(answer)
        return _append_notes(st.root, reply, number)


def _with_notices(messages: list[AnyMessage], notices: list[list[str]]) -> list[AnyMessage]:
    """The messages with every notice where the agent first read it. They stay there until the
    compaction: newer Claude models refuse their own thinking when a message before it is gone
    (harness/thinking.py)."""
    after = defaultdict(list)
    for message_id, text in notices:
        after[message_id].append(HumanMessage(content=text, id="lumina-compaction-due"))
    return [m for message in messages for m in (message, *after.get(message.id, []))]


def _new_messages(messages: list[AnyMessage]) -> int:
    """How many messages of people stand at the end: the agent hasn't acted on them yet."""
    count = 0
    for m in reversed(messages):
        if not (isinstance(m, HumanMessage) and str(m.id or "").startswith("turn-")):
            break
        count += 1
    return count


def _with_update(response: Any, update: dict[str, Any]) -> Any:
    if not update:
        return response
    if isinstance(response, ExtendedModelResponse):
        inner = response.command.update if isinstance(response.command.update, dict) else {}
        return ExtendedModelResponse(
            model_response=response.model_response,
            command=Command(update={**inner, **update}),
        )
    return ExtendedModelResponse(model_response=response, command=Command(update=update))


# -- notes ---------------------------------------------------------------------------------
def _since_notes(messages: list[AnyMessage]) -> list[AnyMessage]:
    """The messages after the agent last wrote its notes."""
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        if isinstance(m, AIMessage):
            for c in m.tool_calls:
                path = str((c.get("args") or {}).get("file_path") or "")
                if c.get("name") in NOTE_WRITERS and (
                    path.startswith("/notes/") or c.get("name", "").startswith("report_")
                ):
                    return messages[i + 1 :]
    return messages


def _read_notes(root: Path, only: tuple[str, ...] | None = None) -> str:
    folder = root / "notes"
    parts = []
    if not folder.is_dir():
        return ""
    for f in sorted(folder.rglob("*")):
        if not f.is_file():
            continue
        rel = "/" + str(f.relative_to(root))
        if only is not None and rel not in only:
            continue
        if rel == "/notes/report-draft.json":
            continue
        if rel == f"/{good_run.FILE}":
            if text := good_run.as_text(root):
                parts.append(f"### {rel} (in short)\n{text}")
            continue
        text = f.read_text(encoding="utf-8", errors="replace")
        if len(text) > 60_000:
            text = text[:60_000] + f"\n… ({len(text):,} characters; read the rest with read_file)"
        parts.append(f"### {rel}\n{text.strip()}")
    return "\n\n".join(parts)


BLOCK = re.compile(r"^===\s*(/notes/[a-z_-]+\.md)\s*===\s*$", re.MULTILINE)


def _append_notes(root: Path, reply: str, number: int) -> list[str]:
    if "NOTHING MISSING" in reply and not BLOCK.search(reply):
        return []
    found = list(BLOCK.finditer(reply))
    blocks: list[tuple[str, str]] = []
    if not found and reply.strip():
        blocks.append(("/notes/progress.md", reply.strip()))
    for i, m in enumerate(found):
        end = found[i + 1].start() if i + 1 < len(found) else len(reply)
        text = reply[m.end() : end].strip()
        if text and m.group(1) in NOTE_FILES:
            blocks.append((m.group(1), text))
    added = []
    for path, text in blocks:
        target = root / path.lstrip("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        old = target.read_text(encoding="utf-8") if target.is_file() else ""
        sep = "\n\n" if old and not old.endswith("\n\n") else ""
        target.write_text(
            f"{old}{sep}## Added by LUMINA before compaction #{number}\n{text}\n",
            encoding="utf-8",
        )
        added.append(path)
    return added


# -- the new context -----------------------------------------------------------------------
def transcript(messages: list[AnyMessage], number: int, kind: str) -> str:
    """The messages as Markdown (what left the context)."""
    out = [f"# Compaction #{number} ({kind}): the context before it\n"]
    for m in messages:
        if isinstance(m, HumanMessage):
            out.append(f"## Message\n{_text(m)}")
        elif isinstance(m, AIMessage):
            text = _text(m).strip()
            out.append("## Agent" + (f"\n{text}" if text else ""))
            for c in m.tool_calls:
                args = json.dumps(c.get("args") or {}, ensure_ascii=False, default=str)
                out.append(f"→ {c.get('name')}({args})")
        elif isinstance(m, ToolMessage):
            content = m.content if isinstance(m.content, str) else str(m.content)
            out.append(f"## Result of {m.name or 'tool'}\n{content}")
    return "\n\n".join(out) + "\n"


def _engineer_messages(stored: list[AnyMessage]) -> tuple[list[str], list[str]]:
    """(every engineer message, every answer to ask_user), word for word."""
    messages: list[str] = []
    answers: list[str] = []
    for m in stored:
        mid = str(getattr(m, "id", "") or "")
        if isinstance(m, HumanMessage) and mid.startswith("turn-") and not mid.endswith("-report"):
            text = _text(m)
            if text.startswith("Start the investigation."):
                first = text.split("\n", 1)[0]
                messages.append(f"{first} (The ticket is under Inputs.)")
            else:
                messages.append(text)
        elif isinstance(m, ToolMessage) and m.name == "ask_user":
            answers.append(m.content if isinstance(m.content, str) else str(m.content))
    return messages, answers


def _pinned(root: Path, notes: str) -> list[str]:
    """The log lines cited in /notes/findings.md, copied from the files."""
    reader = EvidenceReader(root)
    refs: list[str] = []
    for token in re.findall(r"/inputs/[^\s`'\"()\[\],;]+:\d+(?:-\d+)?", notes):
        if token not in refs and LINE_REF.match(token):
            refs.append(token)
    out = []
    for ref in refs[:MAX_PINNED]:
        problem, shown = reader.check(ref)
        if problem or not shown:
            continue
        for i, line in enumerate(shown["lines"]):
            out.append(f"{shown['path']}:{shown['first'] + i} │ {line[:600]}")
    if len(refs) > MAX_PINNED:
        out.append(f"… {len(refs) - MAX_PINNED} more cited lines: see /notes/findings.md")
    return out


def arg_text(args: Any) -> str:
    if not isinstance(args, dict):
        return ""
    parts = []
    for k, v in args.items():
        if k in ("content", "new_string", "old_string") and isinstance(v, str):
            v = f"<{len(v):,} chars>"
        text = json.dumps(v, ensure_ascii=False, default=str)
        parts.append(f"{k}={text[:120]}")
    return ", ".join(parts)


def _ledger_and_coverage(st: TurnState, notes: str) -> tuple[list[str], list[str]]:
    """One line per tool call, and which files were read or searched, from the trace."""
    with st.sessions() as db:
        rows = db.scalars(
            select(Event)
            .where(
                Event.investigation_id == st.investigation_id,
                Event.kind.in_(("tool_call", "tool_result")),
            )
            .order_by(Event.id)
        ).all()
        events = [(e.kind, dict(e.data or {})) for e in rows]
    calls: dict[int, dict[str, Any]] = {}
    for kind, data in events:
        n = int(data.get("n") or 0)
        if not n:
            continue
        entry = calls.setdefault(n, {"n": n})
        if kind == "tool_call":
            entry.update(name=data.get("name"), args=data.get("args"), agent=data.get("agent"))
        else:
            first = str(data.get("preview") or "").strip().split("\n", 1)[0]
            error = bool(data.get("error"))
            prefix = "Error: " if error and not first.startswith("Error") else ""
            entry["result"] = prefix + first[:160]
            entry["error"] = error
            entry.setdefault("name", data.get("name"))
            check = data.get("check") or {}
            if check.get("hidden"):  # the decision model: the agent got only a note
                entry["unread"] = st.decider is None or st.decider.unread(n)
                entry["result"] = (
                    f"hidden, not read: {str(check.get('reason') or 'nothing relevant')[:120]}"
                    if entry["unread"]
                    else "hidden at first, then opened"
                )
    cited = {int(x) for x in re.findall(r"#(\d+)", notes)}
    ordered = [calls[n] for n in sorted(calls)]
    lines: list[str] = []
    groups: dict[str, list[int]] = defaultdict(list)
    keep_from = max(len(ordered) - MAX_LEDGER_LINES, 0)
    for i, c in enumerate(ordered):
        if i < keep_from and c["n"] not in cited:
            groups[str(c.get("name"))].append(c["n"])
            continue
        who = f" [{c['agent']}]" if c.get("agent") not in (None, "main") else ""
        result = f" → {c['result']}" if c.get("result") else ""
        lines.append(f"#{c['n']}{who} {c.get('name')}({arg_text(c.get('args'))}){result}")
    if groups:
        grouped = [f"{name} ×{len(ns)} (#{ns[0]}–#{ns[-1]})" for name, ns in sorted(groups.items())]
        lines.insert(0, "Older calls, grouped: " + "; ".join(grouped))
    return lines, _coverage(ordered, bool(st.tools.good_runs and st.tools.aside))


def _coverage(calls: list[dict[str, Any]], good_run: bool = False) -> list[str]:
    everything = "all files but the good run" if good_run else "all files"
    seen: dict[str, list[str]] = defaultdict(list)
    for c in calls:
        name, args = c.get("name"), c.get("args") or {}
        if not isinstance(args, dict) or c.get("error") or c.get("unread"):
            continue  # a failed, refused or hidden call: the agent read nothing
        files = args.get("files") or args.get("file")
        targets = files if isinstance(files, list) else [files] if files else [everything]
        window = ""
        if args.get("start") or args.get("end"):
            window = f" {args.get('start') or '…'}–{args.get('end') or '…'}"
        if name == "log_search":
            what = f"searched {str(args.get('pattern'))[:80]!r}{window}"
        elif name == "log_slice":
            what = f"read the window{window}"
        elif name == "log_lines":
            what = f"read lines {args.get('first_line')}–{args.get('last_line')}"
        elif name in ("error_groups", "stacktraces"):
            what = f"{name}{window}"
        elif name == "read_file" and str(args.get("file_path") or "").startswith("/inputs/"):
            targets = [str(args.get("file_path"))]
            off, lim = args.get("offset"), args.get("limit")
            what = f"read_file from line {off or 0}" + (f", {lim} lines" if lim else "")
        elif name == "compare_runs":
            targets = [str(args.get("problem") or "").rpartition(":")[0]]
            what = (
                f"compared with {args.get('good')} from line "
                + (str(args.get("problem") or "").rpartition(":")[2])
            )
        else:
            continue
        for t in targets:
            seen[str(t)].append(f"{what} (#{c['n']})")
    out = []
    for target, items in sorted(seen.items()):
        shown = "; ".join(items[-25:])
        more = f" (and {len(items) - 25} earlier)" if len(items) > 25 else ""
        out.append(f"- {target}: {shown}{more}")
    return out


def build_context(
    st: TurnState,
    stored: list[AnyMessage],
    *,
    number: int,
    kind: str,
    todos: list[Any],
    handoff: str,
) -> str:
    root: Path = st.root
    ticket_path = root / "inputs" / "ticket.md"
    ticket = ticket_path.read_text(encoding="utf-8") if ticket_path.is_file() else ""
    if len(ticket) > 40_000:
        ticket = ticket[:40_000] + "\n… (cut: read /inputs/ticket.md)"
    engineer, answers = _engineer_messages(stored)
    notes = _read_notes(root)
    findings = root / "notes" / "findings.md"
    pinned = _pinned(root, findings.read_text(encoding="utf-8") if findings.is_file() else "")
    ledger, coverage = _ledger_and_coverage(st, notes)
    draft = root / "notes" / "report-draft.json"
    draft_line = ""
    if draft.is_file():
        try:
            sections = sorted(json.loads(draft.read_text(encoding="utf-8")).keys())
            draft_line = "Report draft (/notes/report-draft.json) has: " + ", ".join(sections)
        except (ValueError, AttributeError):
            draft_line = "There is a report draft in /notes/report-draft.json."
    plan = "\n".join(
        f"- [{t.get('status', 'pending')}] {t.get('content', '')}"
        for t in todos
        if isinstance(t, dict)
    )
    parts = [
        f"[LUMINA] Your context was compacted (#{number}, {kind}). The conversation before "
        f"it is saved in /history/compaction-{number}.md; the full result of every tool "
        "call #n is in /history/tool-results/<n>.txt. What you need to go on is below.",
        "# Inputs\n" + (ticket.strip() or "(no ticket text)"),
        "# Messages from the engineers (word for word)\n"
        + ("\n\n---\n\n".join(engineer) if engineer else "(none)"),
    ]
    if answers:
        parts.append("# Their answers to your questions (word for word)\n" + "\n\n".join(answers))
    parts.append(
        "# Your notes\n" + (notes or "(no notes)") + (f"\n\n{draft_line}" if draft_line else "")
    )
    if pinned:
        parts.append(
            "# Pinned evidence (the lines your findings cite, copied from the files)\n"
            + "\n".join(pinned)
        )
    parts.append("# Tool-call ledger\n" + ("\n".join(ledger) or "(no tool calls)"))
    if coverage:
        parts.append("# Coverage (what you already read or searched)\n" + "\n".join(coverage))
    parts.append("# Plan\n" + (plan or "(no plan)"))
    parts.append("# Hand-off\n" + (handoff.strip() or "(none)"))
    parts.append(
        "# Notice\n"
        f"You were compacted (#{number}). Look up any earlier result with "
        "read_file('/history/tool-results/<n>.txt'). Don't repeat a call in the ledger "
        "unless you need new parameters. Go on from the hand-off and your plan."
    )
    return "\n\n".join(parts)
