"""Ask the code: questions about a project's code graph, kept with their answers.

A question runs as a background job (harness/codeask.py). When it was asked with an
investigation, a second job filters that investigation's log files down to the lines the code
of the answer can have printed (harness/codelines.py), so the answer is there first.
"""

import logging
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from lumina import audit, jobs
from lumina.config import Settings
from lumina.errors import Conflict, Forbidden, Invalid, NotFound
from lumina.graphs import explore
from lumina.graphs import service as graphs
from lumina.graphs.query import GraphIndex
from lumina.harness import codeask, codelines, llm, logindex
from lumina.harness import config as hconfig
from lumina.harness.runner import INTERNAL
from lumina.models import (
    AskStatus,
    CodeQuestion,
    GraphVersion,
    Investigation,
    InvestigationStatus,
    Job,
    JobStatus,
    LlmModel,
    Project,
    ProjectStatus,
)
from lumina.services import added_files, investigations, people
from lumina.services.people import Caller

log = logging.getLogger("lumina.codeask")

ASK, FILTER = "ask_code", "filter_code_logs"
MAX_QUESTION = 1000
OPEN = (AskStatus.queued, AskStatus.running)

model_factory = llm.make_model  # tests replace it


# -- asking ----------------------------------------------------------------------------------
def ask(
    db: Session,
    settings: Settings,
    project: Project,
    user: Caller,
    question: str,
    investigation_id: uuid.UUID | None = None,
    via: str = "ui",
) -> CodeQuestion:
    question = " ".join(question.split())
    if len(question) < 3:
        raise Invalid("Type a question.")
    if len(question) > MAX_QUESTION:
        raise Invalid(f"A question has at most {MAX_QUESTION:,} characters.")
    if project.status == ProjectStatus.locked:
        reason = f": {project.locked_reason}" if project.locked_reason else ""
        raise Conflict(f"{project.name} is locked{reason}. No questions can be asked.")
    version = graphs.live(db, project.id)
    if version is None or not graphs.index_path(settings, version).is_file():
        raise Conflict(
            f"{project.name} has no code graph yet. Its Graph Manager uploads one on the "
            "project's code graph page."
        )
    model = project.default_model
    if model is None or not model.enabled:
        raise Conflict(f"{project.name} has no default model. The LUMINA Admin sets it.")
    inv = _with_logs(db, settings, project, investigation_id) if investigation_id else None
    q = CodeQuestion(
        project_id=project.id,
        investigation_id=inv.id if inv else None,
        question=question,
        asked_by=user.name,
        asked_by_id=user.person_id,
        asked_via=via,
        status=AskStatus.queued,
        graph_version_id=version.id,
        graph_label=graphs.label(version),
        model_id=model.id,
        model_name=model.name,
    )
    db.add(q)
    db.flush()
    jobs.enqueue(db, ASK, {"question_id": str(q.id)})
    db.commit()
    jobs.wake()
    return q


def _with_logs(
    db: Session, settings: Settings, project: Project, investigation_id: uuid.UUID
) -> Investigation:
    inv = db.get(Investigation, investigation_id)
    if inv is None or inv.project_id != project.id:
        raise Invalid("That investigation is not in this project.")
    if inv.files_deleted_at is not None:
        raise Conflict("The log files of that investigation were deleted.")
    if not inv.files:
        raise Conflict("That investigation has no log files.")
    if inv.status == InvestigationStatus.preparing:
        raise Conflict("The log files of that investigation are still being prepared.")
    if not (investigations.workspace(settings, inv.id) / "inputs").is_dir():
        raise Conflict("That investigation ended before its log files were prepared.")
    if not added_files.in_place(settings, inv):
        raise Conflict(
            "The agent of that investigation hasn't taken its log files over yet. They are there "
            "once its next turn has begun."
        )
    return inv


def get(db: Session, question_id: uuid.UUID) -> CodeQuestion:
    q = db.get(CodeQuestion, question_id)
    if q is None or q.project.deleted_at is not None:
        raise NotFound("Question not found.")
    return q


def listed(
    db: Session, project: Project, text: str = "", limit: int = 30, offset: int = 0
) -> tuple[list[dict[str, Any]], int]:
    """The project's questions, newest first, each with only the start of its answer."""
    q = CodeQuestion
    where = [q.project_id == project.id]
    if text.strip():
        like = text.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where.append(q.question.ilike(f"%{like}%"))
    total = db.scalar(select(func.count(q.id)).where(*where)) or 0
    columns = {
        "id": q.id,
        "question": q.question,
        "status": q.status,
        "asked_by": q.asked_by,
        "asked_by_id": q.asked_by_id,
        "asked_via": q.asked_via,
        "graph_label": q.graph_label,
        "outcome": q.answer["outcome"].as_string(),
        "first": q.answer["answer"][0].as_string(),
        "created_at": q.created_at,
    }
    rows = db.execute(
        select(*columns.values())
        .where(*where)
        .order_by(q.created_at.desc(), q.id)
        .limit(limit)
        .offset(offset)
    )
    return [dict(zip(columns, r, strict=True)) for r in rows], total


def asked(q: CodeQuestion, who: Caller | None) -> bool:
    return people.same(Caller(q.asked_by, q.asked_by_id), who)


def delete(
    db: Session, settings: Settings, q: CodeQuestion, who: Caller, *, is_admin: bool
) -> None:
    if not is_admin and not asked(q, who):
        raise Forbidden(f"Only {q.asked_by} or the LUMINA Admin can delete this question.")
    source = _lines_file(settings, q)
    audit.record(
        db,
        actor=who.name,
        actor_role="lumina_admin" if is_admin else "user",
        action="code_question.delete",
        entity="code_question",
        entity_id=str(q.id),
        summary=f"Deleted a question about the code of {q.project.name}: {q.question[:200]}",
    )
    db.delete(q)
    db.commit()
    if source is not None:
        source.unlink(missing_ok=True)


def forget_logs(db: Session, investigation_ids: set[uuid.UUID]) -> None:
    """These investigations are being deleted completely: their questions stay, without what
    their log files had. The caller commits."""
    db.execute(
        update(CodeQuestion)
        .where(CodeQuestion.investigation_id.in_(investigation_ids))
        .values(logs=None)
    )


def recover(db: Session) -> int:
    """At start-up: a question whose job is gone for good can't finish any more."""
    alive = {
        str((payload or {}).get("question_id"))
        for payload in db.scalars(
            select(Job.payload).where(
                Job.kind.in_((ASK, FILTER)),
                Job.status.in_((JobStatus.queued, JobStatus.running)),
            )
        )
    }
    count = 0
    open_ones = select(CodeQuestion).where(
        CodeQuestion.status.in_(OPEN) | CodeQuestion.logs["status"].as_string().in_(OPEN)
    )
    for q in db.scalars(open_ones).unique():
        if str(q.id) in alive:
            continue
        text = "LUMINA stopped while this ran, several times. Ask again."
        if q.status in OPEN:
            q.status, q.error, q.finished_at = AskStatus.failed, text, datetime.now(UTC)
            count += 1
        if q.logs and q.logs.get("status") in OPEN:
            q.logs = {**q.logs, "status": AskStatus.failed, "error": text}
            count += 1
    db.commit()
    return count


# -- the answer --------------------------------------------------------------------------------
def _failed(ctx: jobs.JobContext, payload: dict[str, Any], message: str) -> None:
    with ctx.sessions() as db:
        q = db.get(CodeQuestion, uuid.UUID(payload["question_id"]))
        if q is not None and q.status != AskStatus.done:
            q.status, q.error = AskStatus.failed, message[:1000]
            q.finished_at = datetime.now(UTC)
            db.commit()


@jobs.handler(ASK, on_failure=_failed)
def run_question(ctx: jobs.JobContext, payload: dict[str, Any]) -> None:
    question_id = uuid.UUID(payload["question_id"])
    with ctx.sessions() as db:
        q = db.get(CodeQuestion, question_id)
        if q is None:
            return
        version = db.get(GraphVersion, q.graph_version_id) if q.graph_version_id else None
        model = db.get(LlmModel, q.model_id) if q.model_id else None
        if version is None or not graphs.index_path(ctx.settings, version).is_file():
            raise RuntimeError("The code graph was deleted before the question ran. Ask again.")
        if model is None or not model.enabled:
            raise RuntimeError(f"The model {q.model_name} is no longer available. Ask again.")
        proxy = hconfig.get_proxy(db)
        index = graphs.index_path(ctx.settings, version)
        graph_map = graphs.graph_md(ctx.settings, version)
        text, project, label = q.question, q.project.name, q.graph_label
        q.status, q.progress = AskStatus.running, "Reading the question"
        window = model.context_window
        db.commit()
        db.expunge(model)

    def progress(step: str) -> None:
        with ctx.sessions() as db:
            there = db.execute(
                update(CodeQuestion).where(CodeQuestion.id == question_id).values(progress=step)
            )
            db.commit()
        if not there.rowcount:
            raise codeask.Stopped

    key = hconfig.proxy_key(ctx.settings, proxy) if proxy.key_encrypted else None
    spent = codeask.Spent()
    answer: dict[str, Any] | None = None
    error = ""
    graph = GraphIndex(index)
    try:
        answer = codeask.run(
            model_factory(model, proxy, key),
            graph,
            text,
            project=project,
            label=label,
            graph_map=graph_map,
            context_window=window,
            spent=spent,
            progress=progress,
        )
    except codeask.Stopped:
        return
    except (codeask.AskFailed, llm.ProxyNotConfigured) as exc:
        error = str(exc)
    except Exception as exc:  # what the proxy says is the useful part
        log.warning("A question failed (model %s)", model.name, exc_info=True)
        error = f"The question failed: {type(exc).__name__}: {exc}"[:1000]
    finally:
        graph.close()
    with ctx.sessions() as db:
        q = db.get(CodeQuestion, question_id)
        if q is None:
            return
        q.status = AskStatus.failed if answer is None else AskStatus.done
        q.answer, q.error, q.progress = answer, error, ""
        q.model_calls = spent.calls
        q.input_tokens, q.output_tokens = spent.input_tokens, spent.output_tokens
        q.cost, q.cost_missing = spent.cost, spent.cost_missing
        q.finished_at = datetime.now(UTC)
        if answer is not None and q.investigation is not None:
            _start_filter(db, q, q.investigation)
        db.commit()
    jobs.wake()


# -- the log lines -----------------------------------------------------------------------------
def _lines_file(settings: Settings, q: CodeQuestion) -> Path | None:
    if q.investigation_id is None:
        return None
    return codelines.lines_file(investigations.workspace(settings, q.investigation_id), str(q.id))


def statements(answer: dict[str, Any]) -> list[codelines.Logged]:
    """The log statements of the answer's code; their place in this list is their number."""
    return [(p["text"], p["pieces"]) for c in answer["code"] for p in c["prints"]]


def cited_texts(answer: dict[str, Any]) -> list[int] | None:
    """The numbers of the log statements in the code that the sentences name; None (all) when
    that code logs nothing."""
    out: list[int] = []
    at = 0
    for c in answer["code"]:
        if c["cited"]:
            out += range(at, at + len(c["prints"]))
        at += len(c["prints"])
    return out or None


def _start_filter(db: Session, q: CodeQuestion, inv: Investigation) -> None:
    if q.answer is None or not statements(q.answer):
        q.logs = {
            "status": "none",
            "error": "The code of this answer has no log statements to look for.",
        }
        return
    run = uuid.uuid4().hex
    q.logs = {"status": AskStatus.queued, "error": "", "run": run}
    jobs.enqueue(
        db,
        FILTER,
        {"question_id": str(q.id), "investigation_id": str(inv.id), "run": run},
    )


def search_logs(
    db: Session, settings: Settings, q: CodeQuestion, investigation_id: uuid.UUID
) -> CodeQuestion:
    """Filter the log files of an investigation by the code of this answer, or do it again."""
    if q.status != AskStatus.done or q.answer is None:
        raise Conflict("The question has no answer yet.")
    if not statements(q.answer):
        raise Conflict("The code of this answer has no log statements to look for.")
    inv = _with_logs(db, settings, q.project, investigation_id)
    before = _lines_file(settings, q)
    q.investigation_id = inv.id
    _start_filter(db, q, inv)
    db.commit()
    if before is not None and before != _lines_file(settings, q):
        before.unlink(missing_ok=True)
    db.refresh(q)
    jobs.wake()
    return q


def _filter_failed(ctx: jobs.JobContext, payload: dict[str, Any], message: str) -> None:
    _put_logs(ctx, payload, {"status": AskStatus.failed, "error": message[:1000]})


def _put_logs(ctx: jobs.JobContext, payload: dict[str, Any], values: dict[str, Any]) -> bool:
    """Write the state of this search; False when it is not wanted any more: the question or
    the log files were deleted, or another search began."""
    with ctx.sessions() as db:
        q = db.scalar(
            select(CodeQuestion)
            .where(CodeQuestion.id == uuid.UUID(payload["question_id"]))
            .with_for_update(of=CodeQuestion)
        )
        if q is None or (q.logs or {}).get("run") != payload["run"]:
            return False
        inv = q.investigation
        if inv is None or inv.files_deleted_at is not None:
            return False
        q.logs = {**q.logs, **values}
        db.commit()
        return True


@jobs.handler(FILTER, on_failure=_filter_failed, one_at_a_time=True)
def run_filter(ctx: jobs.JobContext, payload: dict[str, Any]) -> None:
    def stop() -> None:
        if not _put_logs(ctx, payload, {"status": AskStatus.running}):
            raise codeask.Stopped

    checked = [time.monotonic()]

    def now_and_then() -> None:
        if time.monotonic() - checked[0] > 1:
            stop()
            checked[0] = time.monotonic()

    try:
        stop()
        with ctx.sessions() as db:
            q = db.get_one(CodeQuestion, uuid.UUID(payload["question_id"]))
            wanted = statements(q.answer or {"code": []})
            target = _lines_file(ctx.settings, q)
        if target is None:
            return
        root = investigations.workspace(ctx.settings, uuid.UUID(payload["investigation_id"]))
        index = root / INTERNAL / "logs.sqlite"
        logindex.ensure(root / "inputs", index, lambda _: now_and_then(), now_and_then)
        stop()
        logs = logindex.LogIndex(index)
        try:
            files = logs.files()
            counted, found = codelines.write(logs, wanted, target, stop)
        finally:
            logs.close()
    except codeask.Stopped:
        return
    kept = _put_logs(
        ctx,
        payload,
        {
            "status": AskStatus.done,
            "files": [{"path": f.path, "lines": f.lines} for f in files if f.kind == "text"],
            "not_searched": [
                f"{f.path} ({logindex.BINARY_TEXT.get(f.kind, 'a binary file')})"
                for f in files
                if f.kind != "text"
            ],
            "searched_lines": sum(f.lines for f in files),
            "found_lines": found,
            "texts": [{"count": c.count, "spans": [list(s) for s in c.spans]} for c in counted],
            "finished_at": datetime.now(UTC).isoformat(),
        },
    )
    if not kept:
        target.unlink(missing_ok=True)


def _source(settings: Settings, q: CodeQuestion) -> Path:
    source = _lines_file(settings, q)
    if (q.logs or {}).get("status") != AskStatus.done or source is None or not source.is_file():
        raise NotFound("There are no log lines for this question, or they were deleted.")
    return source


def log_lines(
    settings: Settings, q: CodeQuestion, texts: list[int] | None, offset: int, limit: int
) -> tuple[list[codelines.Kept], int]:
    return codelines.read(_source(settings, q), texts, offset, limit)


def download(settings: Settings, q: CodeQuestion, texts: list[int] | None) -> Iterator[bytes]:
    """The filtered log: each line with its file and number, in time order."""
    source = _source(settings, q)

    def lines() -> Iterator[bytes]:
        for k in codelines.stream(source, texts):
            yield f"{k.path.removeprefix('/inputs/')}:{k.line_no}: {k.text}\n".encode()

    return lines()


# -- around one function ------------------------------------------------------------------------
def around(
    db: Session,
    settings: Settings,
    q: CodeQuestion,
    ref: str,
    follow: str,
    steps: int,
    shown: list[str],
) -> dict[str, Any]:
    """The next callers or calls of one function of the answer that the drawing doesn't show
    yet, with the links to what is there. No model is asked."""
    version = db.get(GraphVersion, q.graph_version_id) if q.graph_version_id else None
    if version is None or not graphs.index_path(settings, version).is_file():
        raise Conflict("The code graph of this answer was deleted. Ask again to use the live one.")
    if follow not in ("calls", "callers", "affected"):
        raise Invalid("Follow the calls, the callers, or what a change can affect.")
    graph = GraphIndex(graphs.index_path(settings, version))
    try:
        node = graph.node(ref)
        if node is None:
            raise NotFound("That code is not in the graph.")
        there = [n for n in (graph.node(r) for r in shown) if n]
        x = explore.around(graph, node, follow, steps, skip={n.n for n in there})
        every = {n.n: n for n in [f.node for f in x.found] + there}
        numbers = {n: i for i, n in enumerate(every)}
        refs = [n.ref for n in every.values()]
        links = [
            codeask.link_entry(x, numbers) for x in explore.links_among(graph, list(every.values()))
        ]
        return {
            "code": [codeask.code_entry(f, 0) for f in x.found],
            "links": [{**x, "from": refs[x["from"]], "to": refs[x["to"]]} for x in links],
            "left_out": x.left_out,
        }
    finally:
        graph.close()
