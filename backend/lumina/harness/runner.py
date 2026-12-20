"""Running one turn: index the logs, build the agent, run it, record how it ended.

The agent's conversation is a LangGraph thread kept with the investigation, in
``.lumina/checkpoints.sqlite`` in its folder: every turn continues where the last one
stopped, a question pauses it (and frees the worker), the answer resumes it, and a turn
cut off by a restart or a failure continues from its last step.
"""

import logging
import os
import sqlite3
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from deepagents import (
    FilesystemPermission,
    GeneralPurposeSubagentProfile,
    HarnessProfile,
    create_deep_agent,
    register_harness_profile,
)
from deepagents.backends import FilesystemBackend
from langchain.agents.middleware import TodoListMiddleware
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from lumina.config import Settings
from lumina.harness import config as hconfig
from lumina.harness import llm, logindex, prompt, trace
from lumina.harness.config import ProxyConfig
from lumina.harness.middleware import LuminaTrace, TurnCancelled, TurnState, _text
from lumina.harness.report_tools import make_report_tools
from lumina.harness.tools import ToolContext, make_ask_user, make_log_tools
from lumina.models import (
    Investigation,
    LlmModel,
    Question,
    Report,
    Turn,
    TurnKind,
    TurnStatus,
)
from lumina.reports import service as reports
from lumina.services.investigations import workspace

log = logging.getLogger("lumina.harness")

# No tracing service, ever (M-4): nothing leaves LUMINA.
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"

INTERNAL = ".lumina"
PERMISSIONS = [
    FilesystemPermission(operations=["read", "write"], paths=[f"/{INTERNAL}/**"], mode="deny"),
    # Only the report tools write the draft, so it always has the template's shape.
    FilesystemPermission(operations=["write"], paths=["/notes/report-draft.json"], mode="deny"),
    FilesystemPermission(operations=["write"], paths=["/notes/**"], mode="allow"),
    FilesystemPermission(operations=["write"], paths=["/**"], mode="deny"),
]

register_harness_profile(
    llm.PROVIDER,
    HarnessProfile(
        # No shell: code runs only in the sandbox (phase 6). Sub-agents are LUMINA's own
        # (phases 6 and 7), so Deep Agents' general-purpose one is off for now.
        excluded_tools=frozenset({"execute"}),
        general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False),
    ),
)

ModelFactory = Callable[[LlmModel, ProxyConfig, str | None], BaseChatModel]
# Tests put a scripted model here.
model_factory: ModelFactory = llm.make_model
# Remind the agent once if its first turn ends without a report (tests of other parts
# switch it off so their scripts stay short).
remind_report = True


def _has_report(sessions: sessionmaker[Session], investigation_id: uuid.UUID) -> bool:
    with sessions() as db:
        return bool(
            db.scalar(select(Report.id).where(Report.investigation_id == investigation_id).limit(1))
        )


def internal_dir(root: Path) -> Path:
    return root / INTERNAL


def _index_logs(st: TurnState, inputs: Path, index_path: Path) -> None:
    if logindex.is_current(inputs, index_path):
        return
    st.event("status", {"text": "Indexing the logs…"})
    last = [0.0]

    def progress(text: str) -> None:
        if time.monotonic() - last[0] > 2:
            last[0] = time.monotonic()
            st.event("status", {"text": text})

    started = time.monotonic()
    logindex.build(inputs, index_path, progress)
    files = logindex.LogIndex(index_path)
    try:
        info = files.files()
    finally:
        files.close()
    lines = sum(f.lines for f in info)
    st.event(
        "status",
        {
            "text": f"Indexed {lines:,} lines in {len(info)} files "
            f"({time.monotonic() - started:.1f} s)."
        },
    )


def _finish(
    sessions: sessionmaker[Session],
    turn_id: int,
    status: str,
    *,
    error: str = "",
    reply: str | None = None,
    question: dict[str, Any] | None = None,
) -> None:
    from lumina.harness import turns  # noqa: PLC0415

    with sessions() as db:
        turn = db.get(Turn, turn_id)
        if turn is None:
            return
        inv = db.get(Investigation, turn.investigation_id)
        turn.status = status
        turn.error = error
        if status != TurnStatus.waiting:
            turn.finished_at = datetime.now(UTC)
            turn.resume = None
        if reply is not None:
            trace.add(
                db,
                turn.investigation_id,
                turn.id,
                "message",
                {"role": "agent", "author": "LUMINA", "text": reply, "turn": turn.number},
            )
        if question is not None:
            q = Question(
                investigation_id=turn.investigation_id,
                turn_id=turn.id,
                questions=question,
            )
            db.add(q)
            db.flush()
            trace.add(
                db,
                turn.investigation_id,
                turn.id,
                "question",
                {"id": str(q.id), "questions": question["items"], "n": question.get("n")},
            )
        trace.add(
            db,
            turn.investigation_id,
            turn.id,
            "turn_finished",
            {"number": turn.number, "status": status, "error": error},
        )
        if inv is not None:
            turns.sync_status(db, inv)
        db.commit()
    trace.notify()


def run_turn(sessions: sessionmaker[Session], settings: Settings, turn_id: int) -> None:
    """Run a claimed turn to its end: a reply, a question, a failure or a cancel."""
    with sessions() as db:
        turn = db.get(Turn, turn_id)
        if turn is None:
            return
        inv = db.get(Investigation, turn.investigation_id)
        model = db.get(LlmModel, turn.model_id) if turn.model_id else None
        proxy = hconfig.get_proxy(db)
        harness = hconfig.get_harness(db)
        if inv is None:
            return
        inv_id: uuid.UUID = inv.id
        agent_type, started_by = inv.agent, inv.started_by
        number, kind, channel = turn.number, turn.kind, turn.channel
        requested_by, text, resume = turn.requested_by, turn.message, turn.resume
        model_name = turn.model_name
        resumed_question = None
        if resume is not None:
            q = db.get(Question, uuid.UUID(resume["question_id"]))
            if q is not None:
                resumed_question = (
                    q.questions.get("tool_call_id", ""),
                    int(q.questions.get("n") or 0),
                )

    if model is None or not model.enabled:
        _finish(
            sessions,
            turn_id,
            TurnStatus.failed,
            error=f"The model {model_name} is no longer available. Pick another one and try again.",
        )
        return

    root = workspace(settings, inv_id)
    inputs = root / "inputs"
    for sub in ("notes", "history/tool-results", INTERNAL):
        (root / sub).mkdir(parents=True, exist_ok=True)
    index_path = internal_dir(root) / "logs.sqlite"
    tools_ctx = ToolContext(root=root, harness=harness, index_path=index_path)
    st = TurnState(
        sessions=sessions,
        investigation_id=inv_id,
        turn_id=turn_id,
        model_name=model_name,
        root=root,
        harness=harness,
        tools=tools_ctx,
        resumed_call=resumed_question,
    )
    st.event("turn_started", {"number": number, "model": model_name, "kind": kind})

    conn: sqlite3.Connection | None = None
    try:
        _index_logs(st, inputs, index_path)
        st.check_cancel()
        ui = channel == "ui"
        key = hconfig.proxy_key(settings, proxy) if proxy.key_encrypted else None
        chat = model_factory(model, proxy, key)
        tools = (
            make_log_tools(tools_ctx)
            + make_report_tools(
                root,
                lambda checked: (
                    reports.make_version(sessions, root, inv_id, turn_id, checked).version
                ),
            )
            + ([make_ask_user()] if ui else [])
        )
        conn = sqlite3.connect(internal_dir(root) / "checkpoints.sqlite", check_same_thread=False)
        agent = create_deep_agent(
            model=chat,
            tools=tools,
            system_prompt=prompt.system_prompt(agent_type, ui),
            middleware=[TodoListMiddleware(), LuminaTrace(st)],
            backend=FilesystemBackend(root_dir=root, virtual_mode=True),
            permissions=PERMISSIONS,
            checkpointer=SqliteSaver(conn),
            name="lumina",
        )
        cfg: dict[str, Any] = {
            "configurable": {"thread_id": str(inv_id)},
            "recursion_limit": 10_000,
        }
        snapshot = agent.get_state(cfg)
        messages = (snapshot.values or {}).get("messages", [])
        marker = f"turn-{turn_id}"
        has_message = any(getattr(m, "id", None) == marker for m in messages)
        agent_input: Any
        if resume is not None:
            agent_input = Command(resume=resume["answer"])
        elif has_message and not snapshot.next:
            # LUMINA stopped after the agent finished but before the turn was closed.
            last = next(
                (
                    _text(m)
                    for m in reversed(messages)
                    if isinstance(m, AIMessage) and not m.tool_calls
                ),
                "",
            )
            _finish(sessions, turn_id, TurnStatus.done, reply=last or "(No reply.)")
            return
        elif has_message or (kind == TurnKind.retry and snapshot.next):
            agent_input = None  # continue from the last step (restart or failure)
        elif kind == TurnKind.retry:
            agent_input = {
                "messages": [
                    HumanMessage(content="Continue the investigation where it stopped.", id=marker)
                ]
            }
        elif kind == TurnKind.start:
            agent_input = {
                "messages": [
                    HumanMessage(content=prompt.start_message(root, started_by), id=marker)
                ]
            }
        else:
            agent_input = {
                "messages": [
                    HumanMessage(content=prompt.chat_message(requested_by, text), id=marker)
                ]
            }
        result = agent.invoke(agent_input, cfg)
        if (
            remind_report
            and not result.get("__interrupt__")
            and kind in (TurnKind.start, TurnKind.retry)
            and not _has_report(sessions, inv_id)
        ):
            # The first turn always ends with a report: remind the agent once.
            st.event("status", {"text": "No report yet: LUMINA asks the agent for one."})
            reminder = HumanMessage(content=prompt.REPORT_REMINDER, id=f"{marker}-report")
            result = agent.invoke({"messages": [reminder]}, cfg)
        interrupts = result.get("__interrupt__") or []
        if interrupts:
            value = interrupts[0].value if hasattr(interrupts[0], "value") else {}
            items = list((value or {}).get("questions") or [])
            call_id, n = (st.asked[0], st.asked[1]) if st.asked else ("", 0)
            _finish(
                sessions,
                turn_id,
                TurnStatus.waiting,
                question={"items": items, "tool_call_id": call_id, "n": n},
            )
            return
        final = next(
            (
                _text(m)
                for m in reversed(result.get("messages", []))
                if isinstance(m, AIMessage) and not m.tool_calls
            ),
            "",
        )
        _finish(
            sessions, turn_id, TurnStatus.done, reply=final or "(The agent ended without a reply.)"
        )
    except TurnCancelled as exc:
        _finish(sessions, turn_id, TurnStatus.cancelled, error=f"Cancelled by {exc.by}.")
    except llm.ProxyNotConfigured as exc:
        _finish(sessions, turn_id, TurnStatus.failed, error=str(exc))
    except Exception as exc:
        log.exception("Turn %s failed", turn_id)
        message = f"{type(exc).__name__}: {exc}"
        _finish(sessions, turn_id, TurnStatus.failed, error=message[:2000])
    finally:
        tools_ctx.close()
        if conn is not None:
            conn.close()
