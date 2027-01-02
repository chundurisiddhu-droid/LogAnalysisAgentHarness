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
from langchain_core.tools import BaseTool
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command, StateSnapshot
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from lumina import jobs
from lumina.agentsetup import service as agentsetup
from lumina.config import Settings
from lumina.fta.report import attach_fault_tree
from lumina.fta.service import ADD_FTA_MESSAGE
from lumina.graphs import choice
from lumina.graphs import service as graphs
from lumina.graphs.query import GraphIndex
from lumina.harness import (
    agent_setup,
    decision,
    fta_tools,
    good_run,
    llm,
    logindex,
    prompt,
    redirects,
    sandbox,
    trace,
)
from lumina.harness import config as hconfig
from lumina.harness.code_tools import make_code_tools
from lumina.harness.compaction import LuminaCompaction
from lumina.harness.config import EndpointConfig
from lumina.harness.endpoints import Endpoints
from lumina.harness.fta_tools import make_fta_tools
from lumina.harness.graph_tools import make_graph_tools
from lumina.harness.middleware import (
    LuminaRedirect,
    LuminaTrace,
    TurnCancelled,
    TurnState,
    _text,
    record_call,
)
from lumina.harness.path_lines import PathLines
from lumina.harness.report_tools import make_report_tools, make_skip_report
from lumina.harness.thinking import LuminaThinking
from lumina.harness.tools import (
    NO_GRAPH,
    NO_LOGS,
    ToolContext,
    describe,
    idle,
    make_ask_user,
    make_log_tools,
)
from lumina.models import (
    WITH_FAULT_TREE,
    AgentType,
    Investigation,
    InvestigationFile,
    LlmModel,
    Project,
    Question,
    Report,
    Turn,
    TurnKind,
    TurnStatus,
)
from lumina.reports import render, template
from lumina.reports import service as reports
from lumina.reports.checks import Checked, EvidenceReader
from lumina.reports.source import attach_source
from lumina.services import added_files, flow, good_runs, no_report, source_code, starting
from lumina.services.investigations import request_part, size_text, workspace, write_manifest
from lumina.source.reading import SourceCode
from lumina.source.store import SourceStore

log = logging.getLogger("lumina.harness")

# No tracing service, ever (M-4): nothing leaves LUMINA.
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"

INTERNAL = ".lumina"
STATUS_SECONDS = 10.0  # between two lines about the indexing in the trace
PERMISSIONS = [
    FilesystemPermission(operations=["read", "write"], paths=[f"/{INTERNAL}/**"], mode="deny"),
    # Only the report tools write the draft, so it always has the template's shape. The same for
    # what a comparison with the good run showed.
    FilesystemPermission(
        operations=["write"], paths=["/notes/report-draft.json", f"/{good_run.FILE}"], mode="deny"
    ),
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

ModelFactory = Callable[[LlmModel, EndpointConfig, str | None], BaseChatModel]
# Tests put a scripted model here.
model_factory: ModelFactory = llm.make_model
# The same for the decision model, which also gets its time limit in seconds.
decision_factory: Callable[[LlmModel, EndpointConfig, str | None, int], BaseChatModel] = (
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
    before = logindex.paths(index_path)
    st.event("status", {"text": "Indexing the new files…" if before else "Indexing the logs…"})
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
        _raise_disk_full(exc)
        raise
    files = logindex.LogIndex(index_path)
    try:
        info = files.files()
    finally:
        files.close()
    new = [f for f in info if f.path not in before]
    lines, seconds = sum(f.lines for f in new), time.monotonic() - started
    text = f"Indexed {lines:,} lines in {_files(len(new), 'new ' if before else '')}"
    text += f" ({seconds:.1f} s)."
    if before:
        text += f" The {_files(len(info) - len(new))} from before stay as they are."
    st.event("status", {"text": text})
    return lines


def _files(count: int, kind: str = "") -> str:
    return f"{count:,} {kind}{'file' if count == 1 else 'files'}"


def _raise_disk_full(exc: Exception) -> None:
    if getattr(exc, "errno", None) == errno.ENOSPC or "disk is full" in str(exc):
        raise DiskFull from exc


def _place_files(st: TurnState, settings: Settings, since: datetime | None) -> added_files.New:
    """Files that were added to the investigation: put them under inputs/ and say so in the
    trace. Cancel is heard on the way."""
    told = [0.0, time.monotonic()]  # the last look at Cancel, the last line in the trace

    def unpacking(count: int, done: int, total: int) -> None:
        now = time.monotonic()
        if now - told[0] < starting.EVERY:
            return
        told[0] = now
        st.check_cancel()
        if now - told[1] > STATUS_SECONDS:
            told[1] = now
            text = f"Unpacking the new files: {size_text(done)} of {size_text(total)}"
            st.event("status", {"text": text})

    try:
        new = added_files.place(st.sessions, settings, st.turn_id, since, unpacking)
    except OSError as exc:
        _raise_disk_full(exc)
        raise
    if new.placed:
        size = size_text(sum(f.size for f in new.files))
        st.event(
            "files_added",
            {
                "text": f"The agent gets {_files(len(new.files), 'new ')} ({size}).",
                "files": [added_files.as_event(f) for f in new.files[: added_files.SHOWN]],
                "count": len(new.files),
            },
        )
    return new


def _news(new: added_files.New, index_path: Path, report: bool, one_flow: bool) -> str:
    """What the agent hears of the new files. In the one flow the stages say what is new to do."""
    if not new.files:
        return ""
    index = logindex.LogIndex(index_path)
    try:
        info = {f.path: f for f in index.files()}
    finally:
        index.close()
    return prompt.new_files(
        [
            (
                (describe(info[path]) if path in info else f"{path} · {f.size:,} bytes")
                + (f" · {prompt.GOOD}" if f.good_run else ""),
                f.added_by or "someone",
                f.gap,
            )
            for f in new.files
            for path in [f"/inputs/{f.input_path}"]
        ],
        first_logs=new.first_logs and not one_flow,
        report=report,
    )


def _files_now(
    sessions: sessionmaker[Session], inv_id: uuid.UUID, number: int, inputs: Path
) -> list[InvestigationFile]:
    """The files of this turn, with their marks (good run or not) as they are now."""
    with sessions() as db:
        files = added_files.of_turn(db, inv_id, number)
        db.expunge_all()
    if good_runs.changed(files):
        write_manifest(inputs, files)
    return files


def _marks(files: list[InvestigationFile], new: added_files.New, report: bool) -> str:
    """What the agent hears of files that people marked as a good run, or not any more. New files
    say it themselves (``_news``)."""
    known = {f.id for f in new.files}
    changed = [f for f in good_runs.changed(files) if f.id not in known]
    return prompt.good_run_marks(
        [good_runs.path_of(f) for f in changed if f.good_run],
        [good_runs.path_of(f) for f in changed if not f.good_run],
        report,
    )


def _stage_changes(files: list[InvestigationFile], new: added_files.New, has: flow.Inputs) -> str:
    """What the agent hears when more or fewer stages run than in its last turn."""
    known = {f.id for f in new.files}
    marks = {f.told_good_run for f in files if f.id not in known}
    return prompt.stage_changes(flow.Inputs(has.graph, True in marks, False in marks), has)


def _stages_ran(has: flow.Inputs) -> Callable[[Checked], list[str]]:
    """The report says which stages of the one flow ran."""

    def attach(checked: Checked) -> list[str]:
        checked.content[render.STAGES] = {"stages": [s.dump() for s in flow.stages(has)]}
        return []

    return attach


def _open_source(
    sessions: sessionmaker[Session],
    given: source_code.Given | None,
    graph: GraphIndex,
    label: str,
) -> SourceCode | None:
    if given is None:
        return None
    return SourceCode(
        SourceStore(given.path),
        graph,
        label,
        given.fits,
        lambda: source_code.gate(sessions, given),
    )


def _good(files: list[InvestigationFile], now: bool = True) -> tuple[str, ...]:
    return tuple(good_runs.path_of(f) for f in files if (f.good_run if now else f.told_good_run))


def _both(
    *attach: Callable[[Checked], list[str]] | None,
) -> Callable[[Checked], list[str]]:
    """What LUMINA adds to a report by itself. All that is wrong is said at once."""

    def run(checked: Checked) -> list[str]:
        return [problem for a in attach if a is not None for problem in a(checked)]

    return run


def _from_chat(agent: AgentType, author: str, text: str, reported: bool) -> str:
    """A message of the chat, as the agent gets it. Add FTA, and that someone wants the report after
    all, stand there in one plain sentence for people; the agent gets the instruction with the tools
    and fields to use."""
    if text == ADD_FTA_MESSAGE and agent == AgentType.rca_fta:
        return prompt.ADD_FTA.format(who=author)
    if not reported and no_report.is_write_now(text):
        return prompt.write_now(author, text)
    return prompt.chat_message(author, text)


def _start_messages(root: Path, started_by: str, request: str) -> list[str]:
    """What the agent gets first: the ticket with the files, and then what the user asked for. The
    ticket is data and the request an instruction, so it isn't among the ticket's texts."""
    if not request:
        return [prompt.start_message(root, started_by)]
    return [
        prompt.start_message(root, started_by, request_part(request)),
        prompt.request_message(started_by, request),
    ]


def _missed(
    sessions: sessionmaker[Session],
    turn_id: int,
    agent: AgentType,
    messages: list[Any],
    reported: bool,
) -> list[str]:
    """Try again after turns that ended before the agent heard of them (cancelled in the queue, or
    their files couldn't be read): what people wrote there."""
    heard = {str(getattr(m, "id", "")) for m in messages}
    out: list[str] = []
    with sessions() as db:
        turn = db.get_one(Turn, turn_id)
        if turn.kind != TurnKind.retry:
            return []
        for t in db.scalars(
            select(Turn)
            .where(Turn.investigation_id == turn.investigation_id, Turn.number < turn.number)
            .order_by(Turn.number.desc())
        ):
            stopped = t.status in (TurnStatus.failed, TurnStatus.cancelled)
            if not stopped or f"turn-{t.id}" in heard:
                break
            if t.kind == TurnKind.message:
                out.insert(0, _from_chat(agent, t.requested_by, t.message, reported))
    return out


def _answer_not_heard(
    sessions: sessionmaker[Session], turn_id: int, snapshot: StateSnapshot
) -> Question | None:
    """Try again after a question was answered, but the turn ended before the agent read the
    answer: it still waits for it."""
    if not snapshot.interrupts:
        return None
    with sessions() as db:
        turn = db.get_one(Turn, turn_id)
        q = db.scalar(
            select(Question)
            .where(Question.investigation_id == turn.investigation_id)
            .order_by(Question.created_at.desc())
            .limit(1)
        )
        db.expunge_all()
    return q if turn.kind == TurnKind.retry and q is not None and q.answer else None


def finish(
    sessions: sessionmaker[Session],
    turn_id: int,
    status: str,
    *,
    error: str = "",
    reply: str | None = None,
    question: dict[str, Any] | None = None,
) -> None:
    from lumina.harness import turns  # noqa: PLC0415

    more = tag = False
    with sessions() as db:
        # Locked, so that a message for the working agent comes either before this or after it.
        turn = db.get(Turn, turn_id, with_for_update=True)
        if turn is None or turn.status != TurnStatus.running:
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
            if status == TurnStatus.done and not turn.cancel_requested_by:
                more = redirects.close(db, inv, turn)
            turns.sync_status(db, inv)
            if status == TurnStatus.done:
                tag = _tag_ticket(db, inv, turn)
        db.commit()
        log.log(
            logging.WARNING if status == TurnStatus.failed else logging.INFO,
            "Turn %s ended: %s%s",
            turn.number,
            status,
            f" ({error})" if error else "",
        )
    trace.notify()
    if more:
        turns.wake()
    if tag:
        jobs.wake()


def run_turn(sessions: sessionmaker[Session], settings: Settings, turn_id: int) -> None:
    """Run a claimed turn to its end: a reply, a question, a failure or a cancel."""
    with sessions() as db:
        turn = db.get(Turn, turn_id)
        if turn is None:
            return
        inv = db.get(Investigation, turn.investigation_id)
        model = db.get(LlmModel, turn.model_id) if turn.model_id else None
        endpoints = Endpoints(db, settings)
        harness = hconfig.get_harness(db)
        if inv is None:
            return
        inv_id: uuid.UUID = inv.id
        agent_type, started_by, request = inv.agent, inv.started_by, inv.additional_request
        start_progress = inv.start_progress
        logs = added_files.has_logs(db, inv.id, turn.number)  # FTA and the one flow start without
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
        # The software of the logs and that of the code, when a person chose another one.
        other = choice.other_software(inv.logs_versions, graph_version)
        two_versions = (other, graph_version.software_version) if other and graph_version else None
        # What the report says it is made with.
        report_graph = graph_label + (
            f" (the problem was seen in software {other})" if other else ""
        )
        # The source code that belongs to this version of the graph, if the agent may read it.
        given, no_source = source_code.for_turn(db, settings, graph_version)
        source_before = trace.last_source(db, inv.id)
        # The agent setup this turn runs with (phase 6): the live global and project
        # versions, or the copy a test run was started with. The turn records which.
        setup = agentsetup.for_turn(db, inv, logs)
        turn.config_versions = setup.record
        sandbox_cfg = sandbox.get_sandbox(db)
        # The decision model: its settings, and what this project does with it.
        decision_cfg = hconfig.get_decision(db)
        decision_model = decision.model_of(db, decision_cfg)
        decision_mode = decision.project_mode(
            decision_cfg, db.get_one(Project, inv.project_id), decision_model
        )
        # Messages that an earlier turn ended without reading, and whether Stop was read already in
        # this one (it goes on after a restart or a question).
        unread = redirects.adopt(db, turn)
        stopped = redirects.stopped_by(db, turn_id)
        sub_models = {
            m.name: m for m in db.scalars(select(LlmModel).where(LlmModel.enabled.is_(True)))
        }
        db.commit()
        asked = db.get(Question, uuid.UUID(resume["question_id"])) if resume is not None else None
        db.expunge_all()

    soft_limit = model.soft_limit_tokens if model else 0
    hard_limit = model.hard_limit_tokens if model else 0
    if model is None or not model.enabled:
        finish(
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
        resumed_call=_call_of(asked),
        stopped_by=stopped,
        fault_tree=agent_type in WITH_FAULT_TREE,
    )
    st.event("turn_started", {"number": number, "model": model_name, "kind": kind})

    conn: sqlite3.Connection | None = None
    graph: GraphIndex | None = None
    code: SourceCode | None = None
    try:
        new = _place_files(st, settings, asked.created_at if asked else None)
        files = _files_now(sessions, inv_id, number, inputs)
        # Also when the last good run lost its mark: a turn that goes on works with the old marks.
        has_good_run = any(f.good_run or f.told_good_run for f in files)
        # Only the one flow goes on without a log of the failure: it has other stages then.
        has = flow.Inputs.of(files, graph_index_path is not None)
        one_flow = agent_type == AgentType.flow
        failure = has.failure or not one_flow
        compares = has_good_run and failure
        start = starting.Progress(sessions, inv_id, start_progress, st.check_cancel)
        lines = _index_logs(st, inputs, index_path, start) if logs else None
        found = {} if lines is None else {"lines": lines}
        if graph_index_path is not None:
            start.step("graph", "Connecting the code graph.", **found)
            graph = GraphIndex(graph_index_path)
            _write_graph_map(root, graph_map)
            code = _open_source(sessions, given, graph, graph_label)
        source = given.record() if given is not None and code is not None else None
        source_now = source["digest"] if source else ""
        if source_now != source_before:
            st.event("source", source or {"off": no_source})
        if graph_note:
            st.event("status", {"text": graph_note})
        start.step("agent", "Building the agent.", **found)
        ui = channel == "ui"
        chat = model_factory(model, *endpoints.of(model))
        agent_setup.materialize(root, setup)
        decision_setup = decision.make_setup(
            decision_cfg,
            decision_mode,
            decision_model,
            lambda m, timeout: decision_factory(m, *endpoints.of(m), timeout),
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
            code=code,
            no_code=no_source[:1].lower() + no_source[1:],
        )

        def tell(tool_call_id: str, data: dict[str, Any]) -> None:
            """For the tab Code of the investigation: how the agent came to the code it read."""
            st.event("code", {**data, "n": tools_ctx.number(tool_call_id)})

        python_tools = (
            agent_setup.make_python_tools(tools_ctx, sandbox_cfg, setup) if sandbox_cfg.on else []
        )

        def model_for(name: str | None) -> tuple[BaseChatModel | None, str | None, str]:
            """A sub-agent's own model, if its header names one that is enabled and whose
            endpoint is set up."""
            if not name or name == model_name:
                return None, None, ""
            try:
                if (m := sub_models.get(name)) is not None:
                    return model_factory(m, *endpoints.of(m)), m.name, ""
            except llm.EndpointNotReady as exc:
                log.warning("A sub-agent can't use its own model: %s", exc)
            return (
                None,
                None,
                f"The model {name} of a sub-agent isn't available; it runs with {model_name}.",
            )

        fta = st.fault_tree
        path_lines = PathLines(
            graph, (lambda: tools_ctx.index) if logs else None, lambda: tools_ctx.good_runs
        )
        fta_main, fta_sub = (
            make_fta_tools(
                root,
                reader,
                turn_number=number,
                on_change=lambda t: st.event("fault_tree", fta_tools.summary(t)),
                logs=logs and failure,
                lines=path_lines,
            )
            if fta
            else ([], [])
        )

        def having(there: object, made: list[BaseTool], why_not: str) -> list[BaseTool]:
            """Tools that read something an investigation may not have. The one flow has them all
            the same, and they say why there is nothing to read; the older agents don't."""
            return made if there else idle(made, why_not) if one_flow else []

        not_compared = good_run.NO_FAILURE if has_good_run else good_run.NO_GOOD_RUN
        tools = (
            having(logs, make_log_tools(tools_ctx), NO_LOGS)
            + having(compares, [good_run.make_compare_runs(tools_ctx)], not_compared)
            + having(
                graph,
                make_graph_tools(
                    graph,
                    tools_ctx.fit,
                    graph_label,
                    (lambda: tools_ctx.index) if logs else None,
                    lambda: tools_ctx.good_runs,
                    tell if code is not None else None,
                ),
                NO_GRAPH,
            )
            + having(
                code,
                make_code_tools(code, tools_ctx.fit, harness.large_output_tokens, tell),
                f"{no_source}, so there is nothing to read.",
            )
            + python_tools
            + fta_main
            + having(
                compares,
                good_run.make_good_run_tools(
                    tools_ctx, number, on_change=lambda found: st.event("good_run", found)
                ),
                not_compared,
            )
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
            failure=failure,
            good_run=has_good_run,
            source=source,
            versions=two_versions,
        )
        # A report with a fault tree needs a review from this turn first, when the reviewer
        # can hand one in.
        review_required = fta and any(
            s["name"] == "reviewer" and any(t.name == "review_result" for t in s["tools"])
            for s in subagents
        )
        tpl = template.for_agent(agent_type, failure)
        tools += make_report_tools(
            root,
            lambda checked: (
                reports.make_version(
                    sessions, root, inv_id, turn_id, checked, graph_id, report_graph
                ).version
            ),
            reader,
            tpl,
            _both(
                attach_fault_tree(
                    root,
                    reader,
                    turn=number,
                    review_required=review_required,
                    needs_gaps=lambda label: (
                        agent_type == AgentType.fta or (one_flow and label != "confirmed")
                    ),
                    recount=path_lines.refresh,
                )
                if fta
                else None,
                good_run.attach_good_run(
                    tools_ctx, reader, stopped=lambda: st.stopped_by, compares=compares
                ),
                _stages_ran(has) if one_flow else None,
                attach_source(source),
            ),
            stopped=lambda: st.stopped_by,
        )
        tools.append(
            make_skip_report(
                lambda words: no_report.who_asked(sessions, inv_id, words),
                lambda words, by: no_report.record(sessions, inv_id, turn_id, words, by),
                lambda: _has_report(sessions, inv_id),
            )
        )
        tools += [make_ask_user()] if ui else []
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
                good_run=has_good_run,
                failure=failure,
                source=source,
                no_source=no_source,
                versions=two_versions,
            ),
            middleware=[
                # Replaces Deep Agents' summarisation in the main agent (same name).
                LuminaCompaction(st, soft=soft_limit, hard=hard_limit, grace=harness.grace_calls),
                TodoListMiddleware(),
                LuminaRedirect(st),
                LuminaTrace(st),
                LuminaThinking(st),
            ],
            subagents=subagents,
            backend=FilesystemBackend(root_dir=root, virtual_mode=True),
            permissions=PERMISSIONS,
            checkpointer=SqliteSaver(conn),
            name="lumina",
        )
        cfg: dict[str, Any] = {
            "configurable": {"thread_id": str(inv_id)},
            "recursion_limit": 15_000,  # 3 for each model call: before it, the call, its tools
        }
        snapshot = agent.get_state(cfg)
        messages = (snapshot.values or {}).get("messages", [])
        marker = f"turn-{turn_id}"
        has_message = any(getattr(m, "id", None) == marker for m in messages)
        reported = _has_report(sessions, inv_id)
        missed = _missed(sessions, turn_id, agent_type, messages, reported)
        news = _news(new, index_path, reported, one_flow)
        # The first message lists all files with their marks.
        marks = _marks(files, new, reported) if messages else ""
        if one_flow and messages:
            marks = "\n\n".join(x for x in (marks, _stage_changes(files, new, has)) if x)
        if messages and (changed := prompt.source_changes(source_before, source_now, no_source)):
            marks = "\n\n".join(x for x in (marks, changed) if x)
        # The first messages of the investigation, if no turn has got as far as the agent yet.
        first = [] if messages else _start_messages(root, started_by, request)
        if resume is None and (q := _answer_not_heard(sessions, turn_id, snapshot)) is not None:
            resume, st.resumed_call = {"answer": q.answer}, _call_of(q)
        agent_input: Any
        if resume is not None:
            note = "\n\n".join(x for x in (*missed, news, marks) if x)
            agent_input = Command(
                resume={**resume["answer"], "files": bool(new.files), "note": note}
            )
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
            finish(sessions, turn_id, TurnStatus.done, reply=last or "(No reply.)")
            return
        elif has_message or (
            kind == TurnKind.retry
            and snapshot.next
            and not (missed or new.files or marks or unread)
        ):
            agent_input = None  # continue from the last step (restart or failure)
        else:
            asked_now = kind == TurnKind.message
            said = [_from_chat(agent_type, requested_by, text, reported)] if asked_now else missed
            if not said and not first:
                said = [prompt.CONTINUE]
            elif missed and snapshot.next:
                said = [prompt.CONTINUE, *said]
            if said and graph_note:
                said[0] = prompt.with_note(said[0], graph_note)
            said += [x for x in (news, marks) if x]
            # The start is a message of its own: compaction keeps the others word for word.
            texts = first + (["\n\n".join(said)] if said else [])
            ids = [*[f"{marker}-start", f"{marker}-request"][: len(texts) - 1], marker]
            agent_input = {
                "messages": [HumanMessage(content=t, id=i) for t, i in zip(texts, ids, strict=True)]
            }
        # A turn that goes on in the middle still has the marks that the agent was told of.
        heard = agent_input is not None
        tools_ctx.good_runs = _good(files, now=heard)
        if heard:
            tools_ctx.new_good_runs = _good(good_runs.changed(files))
            good_runs.told(sessions, files)
        added_files.told(sessions, turn_id, new.files)
        start.step(starting.DONE, "The agent is working.")
        if first and request:
            # The page shows the agent's next words as its answer to the request.
            st.event("request", {"by": started_by})
        result = agent.invoke(agent_input, cfg)
        if (
            remind_report
            and not result.get("__interrupt__")
            and (
                first
                or st.stopped_by
                or kind in (TurnKind.start, TurnKind.retry)
                or no_report.is_write_now(text)
            )
            and not _has_report(sessions, inv_id)
            and not no_report.asked_for(sessions, turn_id)
        ):
            # The first turn ends with a report, unless someone wanted none: remind the agent once.
            st.event("status", {"text": "No report yet: LUMINA asks the agent for one."})
            reminder = HumanMessage(content=prompt.REPORT_REMINDER, id=f"{marker}-report")
            result = agent.invoke({"messages": [reminder]}, cfg)
        interrupts = result.get("__interrupt__") or []
        if interrupts:
            value = interrupts[0].value if hasattr(interrupts[0], "value") else {}
            items = list((value or {}).get("questions") or [])
            call_id, n = (st.asked[0], st.asked[1]) if st.asked else ("", 0)
            finish(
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
        finish(
            sessions, turn_id, TurnStatus.done, reply=final or "(The agent ended without a reply.)"
        )
    except TurnCancelled as exc:
        finish(sessions, turn_id, TurnStatus.cancelled, error=f"Cancelled by {exc.by}.")
    except (llm.EndpointNotReady, DiskFull, added_files.CantAdd) as exc:
        finish(sessions, turn_id, TurnStatus.failed, error=str(exc))
    except Exception as exc:
        log.exception("Turn %s failed", number)
        message = f"{type(exc).__name__}: {exc}"
        finish(sessions, turn_id, TurnStatus.failed, error=message[:2000])
    finally:
        tools_ctx.close()
        if code is not None:
            code.close()
        if graph is not None:
            graph.close()
        if conn is not None:
            conn.close()


def _call_of(q: Question | None) -> tuple[str, int] | None:
    """The call of ask_user that a question came from, and its number."""
    return (q.questions.get("tool_call_id", ""), int(q.questions.get("n") or 0)) if q else None


def _tag_ticket(db: Session, inv: Investigation, turn: Turn) -> bool:
    """Is there a tag to add to the ticket now? Never a reason to lose the turn."""
    from lumina.services import ticket_tags  # noqa: PLC0415

    try:
        with db.begin_nested():
            return ticket_tags.turn_done(db, inv, turn)
    except Exception:
        log.exception("Asking for the ticket's tag failed for investigation %s", inv.id)
        return False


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
