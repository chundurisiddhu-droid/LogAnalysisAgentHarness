"""Running one turn: index the logs, build the agent, run it, record how it ended.

The agent's conversation is a LangGraph thread kept with the investigation, in
``.lumina/checkpoints.sqlite`` in its folder: every turn continues where the last one
stopped, a question pauses it (and frees the worker), the answer resumes it, and a turn
cut off by a restart or a failure continues from its last step.
"""

import errno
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

from lumina.agentsetup import service as agentsetup
from lumina.config import Settings
from lumina.fta.report import attach_fault_tree
from lumina.graphs import service as graphs
from lumina.graphs.query import GraphIndex
from lumina.harness import agent_setup, decision, fta_tools, llm, logindex, prompt, sandbox, trace
from lumina.harness import config as hconfig
from lumina.harness.compaction import LuminaCompaction
from lumina.harness.config import ProxyConfig
from lumina.harness.fta_tools import make_fta_tools
from lumina.harness.graph_tools import make_graph_tools
from lumina.harness.middleware import LuminaTrace, TurnCancelled, TurnState, _text, record_call
from lumina.harness.report_tools import make_report_tools
from lumina.harness.tools import ToolContext, make_ask_user, make_log_tools
from lumina.models import (
    WITH_FAULT_TREE,
    AgentType,
    Investigation,
    LlmModel,
    Project,
    Question,
    Report,
    Turn,
    TurnKind,
    TurnStatus,
)
from lumina.reports import service as reports
from lumina.reports import template
from lumina.reports.checks import EvidenceReader
from lumina.services import starting
from lumina.services.investigations import size_text, workspace

log = logging.getLogger("lumina.harness")

# No tracing service, ever (M-4): nothing leaves LUMINA.
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"

INTERNAL = ".lumina"
STATUS_SECONDS = 10.0  # between two lines about the indexing in the trace
PERMISSIONS = [
    FilesystemPermission(operations=["read", "write"], paths=[f"/{INTERNAL}/**"], mode="deny"),
    # Only the report tools write the draft, so it always has the template's shape.
    FilesystemPermission(operations=["write"], paths=["/notes/report-draft.json"], mode="deny"),
    FilesystemPermission(operations=["write"], paths=["/notes/**"], mode="allow"),
    # Scripts the agent writes for run_python (phase 6).
    FilesystemPermission(operations=["write"], paths=["/scripts/session/**"], mode="allow"),
    FilesystemPermission(operations=["write"], paths=["/**"], mode="deny"),
]

register_harness_profile(
    llm.PROVIDER,
    HarnessProfile(
        # No shell: code runs only in the sandbox (run_python). No delete: the notes and
        # scripts of an investigation stay. Sub-agents are LUMINA's own (the agent setup's,
        # and phase 7's), so Deep Agents' general-purpose one is off.
        excluded_tools=frozenset({"execute", "delete"}),
        general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False),
    ),
)

ModelFactory = Callable[[LlmModel, ProxyConfig, str | None], BaseChatModel]
# Tests put a scripted model here.
model_factory: ModelFactory = llm.make_model
# The same for the decision model, which also gets its time limit in seconds.
decision_factory: Callable[[LlmModel, ProxyConfig, str | None, int], BaseChatModel] = (
    llm.make_decision_model
)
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


class DiskFull(Exception):
    def __init__(self) -> None:
        super().__init__("The server's disk is full.")


def _index_logs(
    st: TurnState, inputs: Path, index_path: Path, start: starting.Progress
) -> int | None:
    """Reads every line of the logs into the index; the number of lines, or None if they are in it
    already. Cancel is heard on the way (``start`` checks it about once a second)."""
    if logindex.is_current(inputs, index_path):
        return None
    st.event("status", {"text": "Indexing the logs…"})
    start.step("index", "Indexing the logs.")
    started = time.monotonic()
    told = [started]

    def progress(p: logindex.Progress) -> None:
        so_far = f"{size_text(p.done)} of {size_text(p.total)}"
        start.tick(
            f"Indexing the logs: {so_far}.",
            done=p.done,
            total=p.total,
            lines=p.lines,
            file=p.file.rsplit("/", 1)[-1],
        )
        if time.monotonic() - told[0] > STATUS_SECONDS:
            told[0] = time.monotonic()
            text = f"Indexing {p.file} ({p.number} of {p.count}), {so_far}"
            st.event("status", {"text": text})

    try:
        logindex.ensure(
            inputs, index_path, progress, waiting=lambda: start.tick("Indexing the logs.")
        )
    except (OSError, sqlite3.OperationalError) as exc:
        if getattr(exc, "errno", None) == errno.ENOSPC or "disk is full" in str(exc):
            raise DiskFull from exc
        raise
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
    return lines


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
        log.log(
            logging.WARNING if status == TurnStatus.failed else logging.INFO,
            "Turn %s ended: %s%s",
            turn.number,
            status,
            f" ({error})" if error else "",
        )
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
        start_progress = inv.start_progress
        logs = bool(inv.files)  # only FTA can start without
        number, kind, channel = turn.number, turn.kind, turn.channel
        requested_by, text, resume = turn.requested_by, turn.message, turn.resume
        model_name = turn.model_name
        # The code graph this turn uses (the investigation's, or the live one if that was
        # deleted), and its map for the workspace.
        graph_version, graph_note = graphs.for_turn(db, settings, inv)
        graph_id = graph_version.id if graph_version else None
        graph_label = graphs.label(graph_version) if graph_version else ""
        graph_index_path = graphs.index_path(settings, graph_version) if graph_version else None
        graph_map = graphs.graph_md(settings, graph_version) if graph_version else ""
        # The agent setup this turn runs with (phase 6): the live global and project
        # versions, or the copy a test run was started with. The turn records which.
        setup = agentsetup.for_turn(db, inv)
        turn.config_versions = setup.record
        sandbox_cfg = sandbox.get_sandbox(db)
        # The decision model: its settings, and what this project does with it.
        decision_cfg = hconfig.get_decision(db)
        decision_model = decision.model_of(db, decision_cfg)
        decision_mode = decision.project_mode(
            decision_cfg, db.get_one(Project, inv.project_id), decision_model
        )
        sub_models = {
            m.name: m for m in db.scalars(select(LlmModel).where(LlmModel.enabled.is_(True)))
        }
        db.commit()
        resumed_question = None
        if resume is not None:
            q = db.get(Question, uuid.UUID(resume["question_id"]))
            if q is not None:
                resumed_question = (
                    q.questions.get("tool_call_id", ""),
                    int(q.questions.get("n") or 0),
                )

    soft_limit = model.soft_limit_tokens if model else 0
    hard_limit = model.hard_limit_tokens if model else 0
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
    graph: GraphIndex | None = None
    try:
        start = starting.Progress(sessions, inv_id, start_progress, st.check_cancel)
        lines = _index_logs(st, inputs, index_path, start) if logs else None
        found = {} if lines is None else {"lines": lines}
        if graph_index_path is not None:
            start.step("graph", "Connecting the code graph.", **found)
            graph = GraphIndex(graph_index_path)
            _write_graph_map(root, graph_map)
        if graph_note:
            st.event("status", {"text": graph_note})
        start.step("agent", "Building the agent.", **found)
        ui = channel == "ui"
        key = hconfig.proxy_key(settings, proxy) if proxy.key_encrypted else None
        chat = model_factory(model, proxy, key)
        agent_setup.materialize(root, setup)
        decision_setup = decision.make_setup(
            decision_cfg,
            decision_mode,
            decision_model,
            lambda m, timeout: decision_factory(m, proxy, key, timeout),
        )
        if decision_setup.note:
            st.event("status", {"text": decision_setup.note})
        decider = st.decider = decision.Decider(
            sessions,
            inv_id,
            turn_id,
            root,
            decision_setup,
            script_tools=agent_setup.scripts(setup),
            record_call=lambda message, ms, name: record_call(
                st, decision.AGENT, message, ms, name, text=""
            ),
            on_status=lambda text: st.event("status", {"text": text}),
        )
        reader = EvidenceReader(
            root,
            graph,
            graph_label,
            unread=decider.unread,
            call=lambda n: trace.tool_call(sessions, inv_id, n),
        )
        python_tools = (
            agent_setup.make_python_tools(tools_ctx, sandbox_cfg, setup) if sandbox_cfg.on else []
        )

        def model_for(name: str | None) -> tuple[BaseChatModel | None, str | None, str]:
            """A sub-agent's own model, if its header names one that is enabled."""
            if not name or name == model_name:
                return None, None, ""
            m = sub_models.get(name)
            if m is None:
                return (
                    None,
                    None,
                    (
                        f"The model {name} of a sub-agent isn't available; it runs with "
                        f"{model_name}."
                    ),
                )
            return model_factory(m, proxy, key), m.name, ""

        fta = agent_type in WITH_FAULT_TREE
        fta_main, fta_sub = (
            make_fta_tools(
                root,
                reader,
                turn_number=number,
                on_change=lambda t: st.event("fault_tree", fta_tools.summary(t)),
                logs=logs,
            )
            if fta
            else ([], [])
        )
        tools = (
            (make_log_tools(tools_ctx) if logs else [])
            + (
                make_graph_tools(
                    graph, tools_ctx.fit, graph_label, (lambda: tools_ctx.index) if logs else None
                )
                if graph
                else []
            )
            + python_tools
            + fta_main
        )
        subagents = agent_setup.subagent_specs(
            setup,
            tools,
            st,
            model_for,
            graph_label=graph_label or None,
            extra_tools=fta_sub,
            checks=decider.prompt_rules(),
            logs=logs,
        )
        # A report with a fault tree needs a review from this turn first, when the reviewer
        # can hand one in.
        review_required = fta and any(
            s["name"] == "reviewer" and any(t.name == "review_result" for t in s["tools"])
            for s in subagents
        )
        tpl = template.for_agent(agent_type)
        tools += make_report_tools(
            root,
            lambda checked: (
                reports.make_version(
                    sessions, root, inv_id, turn_id, checked, graph_id, graph_label
                ).version
            ),
            reader,
            tpl,
            attach_fault_tree(
                root,
                reader,
                turn=number,
                review_required=review_required,
                needs_gaps=agent_type == AgentType.fta,
            )
            if fta
            else None,
        ) + ([make_ask_user()] if ui else [])
        setup_text = agent_setup.setup_prompt(
            setup,
            python_on=sandbox_cfg.on,
            script_tools=[t.name for t in python_tools if t.name != "run_python"],
            has_subagents=bool(subagents),
        )
        conn = sqlite3.connect(internal_dir(root) / "checkpoints.sqlite", check_same_thread=False)
        agent = create_deep_agent(
            model=chat,
            tools=tools,
            system_prompt=prompt.system_prompt(
                agent_type,
                ui,
                graph_label or None,
                setup=setup_text,
                checks=decider.prompt_rules(),
                logs=logs,
            ),
            middleware=[
                # Replaces Deep Agents' summarisation in the main agent (same name).
                LuminaCompaction(st, soft=soft_limit, hard=hard_limit, grace=harness.grace_calls),
                TodoListMiddleware(),
                LuminaTrace(st),
            ],
            subagents=subagents,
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
            _measure_checks(sessions, inv_id, root, harness)
            _finish(sessions, turn_id, TurnStatus.done, reply=last or "(No reply.)")
            return
        elif has_message or (kind == TurnKind.retry and snapshot.next):
            agent_input = None  # continue from the last step (restart or failure)
        elif kind == TurnKind.retry:
            agent_input = {
                "messages": [
                    HumanMessage(
                        content=prompt.with_note(
                            "Continue the investigation where it stopped.", graph_note
                        ),
                        id=marker,
                    )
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
                    HumanMessage(
                        content=prompt.with_note(
                            prompt.chat_message(requested_by, text), graph_note
                        ),
                        id=marker,
                    )
                ]
            }
        start.step(starting.DONE, "The agent is working.")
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
        _measure_checks(sessions, inv_id, root, harness)
        _finish(
            sessions, turn_id, TurnStatus.done, reply=final or "(The agent ended without a reply.)"
        )
    except TurnCancelled as exc:
        _finish(sessions, turn_id, TurnStatus.cancelled, error=f"Cancelled by {exc.by}.")
    except (llm.ProxyNotConfigured, DiskFull) as exc:
        _finish(sessions, turn_id, TurnStatus.failed, error=str(exc))
    except Exception as exc:
        log.exception("Turn %s failed", number)
        message = f"{type(exc).__name__}: {exc}"
        _finish(sessions, turn_id, TurnStatus.failed, error=message[:2000])
    finally:
        tools_ctx.close()
        if graph is not None:
            graph.close()
        if conn is not None:
            conn.close()


def _measure_checks(
    sessions: sessionmaker[Session], inv_id: uuid.UUID, root: Path, harness: hconfig.HarnessConfig
) -> None:
    """Was the decision model right in this investigation? Never a reason to fail the turn."""
    try:
        decision.measure(sessions, inv_id, root, harness.large_output_tokens)
    except Exception:
        log.exception("Measuring the decision model failed for investigation %s", inv_id)


def _write_graph_map(root: Path, text: str) -> None:
    """Put the graph's map where the agent reads it: /graph/graph.md (read-only to it)."""
    target = root / "graph" / "graph.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.is_file() or target.read_text(encoding="utf-8") != text:
        target.write_text(text, encoding="utf-8")
