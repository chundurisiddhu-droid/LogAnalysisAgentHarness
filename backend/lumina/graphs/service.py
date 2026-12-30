"""Graph versions: upload, check, make live, roll back, delete (docs/08, F-4, F-6).

Who may do what: the LUMINA Admin everything; a project's Graph Manager upload, notes,
make live and roll back on that project only. Deleting stays with the LUMINA Admin, and
only the LUMINA Admin can make a version live when a check failed (with a reason).

A graph can also come in by itself (docs/08, F-41): the same version, uploaded by "LUMINA" with
the role "system". What differs is in :mod:`lumina.graphs.arrivals`.

Several versions can be live at the same time, for people to choose from, when a LUMINA Admin has
switched that on: :mod:`lumina.graphs.choice`. The version with the status ``live`` is then the
default.
"""

import json
import logging
import shutil
import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import ijson
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from lumina import audit, jobs
from lumina.config import Settings
from lumina.errors import Conflict, Forbidden, Invalid, NotFound
from lumina.graphs import arrivals, checks, choice, graphmd, reader
from lumina.graphs.index import Builder
from lumina.graphs.query import GraphIndex
from lumina.models import (
    AdminRole,
    GraphArrival,
    GraphStatus,
    GraphVersion,
    Investigation,
    Project,
)
from lumina.services.uploads import append_chunk, clean_filename

log = logging.getLogger("lumina.graphs")

INDEX = "graph.sqlite"
COPY = "graph.json.gz"
MAP = "graph.md"
PART = "upload.part"
PROGRESS_SECONDS = 2.0


# -- paths -------------------------------------------------------------------------------
def folder(settings: Settings, version: GraphVersion) -> Path:
    return settings.data_dir / "graphs" / str(version.project_id) / str(version.id)


def index_path(settings: Settings, version: GraphVersion) -> Path:
    return folder(settings, version) / INDEX


def map_path(settings: Settings, version: GraphVersion) -> Path:
    return folder(settings, version) / MAP


def label(version: GraphVersion) -> str:
    """How a version is named in reports and the UI: v3 · code 12 Dec 2026 · 24.12.1 · abc1234."""
    parts = [f"v{version.number}", f"code date {version.code_date.isoformat()}"]
    if version.software_version:
        parts.append(f"software {version.software_version}")
    if version.built_at_commit:
        parts.append(f"commit {version.built_at_commit[:7]}")
    return " · ".join(parts)


# -- reading -----------------------------------------------------------------------------
def get(db: Session, project: Project, version_id: Any) -> GraphVersion:
    try:
        vid = uuid.UUID(str(version_id))
    except ValueError as exc:
        raise NotFound("Graph version not found.") from exc
    version = db.get(GraphVersion, vid)
    if version is None or version.project_id != project.id:
        raise NotFound("Graph version not found.")
    return version


def versions(db: Session, project: Project) -> list[GraphVersion]:
    return list(
        db.scalars(
            select(GraphVersion)
            .where(GraphVersion.project_id == project.id)
            .order_by(GraphVersion.number.desc())
        )
    )


def live(db: Session, project_id: uuid.UUID) -> GraphVersion | None:
    return db.scalar(
        select(GraphVersion).where(
            GraphVersion.project_id == project_id, GraphVersion.status == GraphStatus.live
        )
    )


def live_by_project(db: Session, project_ids: list[uuid.UUID]) -> dict[uuid.UUID, GraphVersion]:
    if not project_ids:
        return {}
    rows = db.scalars(
        select(GraphVersion).where(
            GraphVersion.project_id.in_(project_ids), GraphVersion.status == GraphStatus.live
        )
    )
    return {v.project_id: v for v in rows}


def graph_md(settings: Settings, version: GraphVersion) -> str:
    path = map_path(settings, version)
    return path.read_text(encoding="utf-8") if path.is_file() else ""


# -- who may do what ---------------------------------------------------------------------
def require_role(role: str, *allowed: str) -> None:
    if role not in allowed:
        raise Forbidden("Only the LUMINA Admin can do this.")


# -- upload ------------------------------------------------------------------------------
def create(
    db: Session,
    settings: Settings,
    project: Project,
    *,
    filename: str,
    size: int,
    code_date: date,
    software_version: str,
    notes: str,
    make_live_if_pass: bool,
    actor: str,
    role: str,
) -> GraphVersion:
    name = clean_filename(filename)
    if not name.lower().endswith((".zip", ".json")):
        raise Invalid("Upload graphify-out.zip, or graph.json on its own.")
    if size <= 0:
        raise Invalid("The file is empty.")
    if size > settings.max_graph_upload_bytes:
        gb = settings.max_graph_upload_bytes / 1024**3
        raise Invalid(f"Graph uploads can be up to {gb:.0f} GB.")
    software_version = software_version.strip()
    if not software_version and role != arrivals.ROLE:
        raise Invalid("Give the software version the graph was built from.")
    # Lock the project row so two uploads don't take the same number.
    db.execute(select(Project.id).where(Project.id == project.id).with_for_update())
    number = (
        db.scalar(
            select(func.max(GraphVersion.number)).where(GraphVersion.project_id == project.id)
        )
        or 0
    ) + 1
    version = GraphVersion(
        project_id=project.id,
        number=number,
        status=GraphStatus.receiving,
        filename=name,
        upload_size=size,
        code_date=code_date,
        software_version=software_version[:80],
        notes=notes.strip(),
        make_live_if_pass=make_live_if_pass,
        uploaded_by=actor,
        uploaded_role=role,
        checks=[],
        stats={},
        progress={},
    )
    db.add(version)
    db.flush()
    path = folder(settings, version)
    path.mkdir(parents=True, exist_ok=True)
    (path / PART).touch()
    came = arrivals.by_itself(version)
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="graph.arrived" if came else "graph.upload_started",
        entity="graph_version",
        entity_id=str(version.id),
        summary=f"A graph of {project.key} came in by itself ({name})"
        if came
        else f"Graph v{number} of {project.key} upload started ({name})",
        after={
            "code_date": code_date.isoformat(),
            "software_version": version.software_version,
            "make_live_if_pass": make_live_if_pass,
        },
    )
    return version


async def write_chunk(
    settings: Settings, version: GraphVersion, offset: int, body: AsyncIterator[bytes]
) -> GraphVersion:
    if version.status != GraphStatus.receiving:
        raise Conflict("This upload is already complete.")
    path = folder(settings, version) / PART
    version.received = await append_chunk(path, version.received, version.upload_size, offset, body)
    return version


def complete(db: Session, version: GraphVersion) -> GraphVersion:
    if version.status != GraphStatus.receiving:
        return version
    if version.received != version.upload_size:
        raise Conflict(f"Only {version.received} of {version.upload_size} bytes have arrived.")
    version.status = GraphStatus.checking
    version.progress = {"stage": "Waiting to be read", "done": 0, "total": 0}
    jobs.enqueue(db, "graph_check", {"version_id": str(version.id)})
    return version


# -- the check job -----------------------------------------------------------------------
class _Progress:
    def __init__(self, ctx: jobs.JobContext, version_id: uuid.UUID) -> None:
        self.ctx, self.version_id = ctx, version_id
        self.stage, self.total, self.last = "", 0, 0.0

    def set(self, stage: str, done: int = 0, total: int = 0, force: bool = True) -> None:
        now = time.monotonic()
        if not force and now - self.last < PROGRESS_SECONDS:
            return
        self.last = now
        self.stage = stage
        with self.ctx.sessions() as db:
            db.execute(
                update(GraphVersion)
                .where(GraphVersion.id == self.version_id)
                .values(progress={"stage": stage, "done": done, "total": total})
            )
            db.commit()

    def bytes(self, stage: str, total: int) -> Any:
        return lambda done: self.set(stage, done, total, force=False)


def _check_failed(ctx: jobs.JobContext, payload: dict[str, Any], error: str) -> None:
    with ctx.sessions() as db:
        version = db.get(GraphVersion, uuid.UUID(payload["version_id"]))
        if version is not None and version.status == GraphStatus.checking:
            version.status = GraphStatus.failed
            version.error = error[:2000]
            version.progress = {}
            came = arrivals.of_version(db, version)
            if came is not None:
                came.outcome = "stopped"
                look_again(db, version)
            db.commit()


def look_again(db: Session, version: GraphVersion) -> None:
    """The next graph may be waiting in the project's folder: they are taken one at a time."""
    jobs.enqueue(db, "graph_take", {"project_id": str(version.project_id)})


def _finish_check(
    ctx: jobs.JobContext,
    version_id: uuid.UUID,
    results: checks.Results,
    values: dict[str, Any],
    same_as: int | None = None,
) -> None:
    with ctx.sessions() as db:
        version = db.get(GraphVersion, version_id)
        if version is None:
            return
        project = db.get(Project, version.project_id)
        came = arrivals.of_version(db, version)
        if came is not None and same_as is not None:
            _drop_same(db, ctx.settings, version, came, same_as, project)
            return
        version.status = GraphStatus.checked
        version.result = results.result
        version.checks = results.items
        version.diff = results.diff
        version.checked_at = datetime.now(UTC)
        version.progress = {}
        for k, v in values.items():
            setattr(version, k, v)
        audit.record(
            db,
            actor="LUMINA",
            actor_role="system",
            action="graph.checked",
            entity="graph_version",
            entity_id=str(version.id),
            summary=f"Graph v{version.number} of {project.key if project else '?'} checked: "
            f"{results.result}",
        )
        go = version.make_live_if_pass and results.result == "pass"
        if came is not None:
            now = choice.compared_with(db, version, live(db, version.project_id))
            go = go and arrivals.may_go_live(db, version, now)
            waits = {"fail": "stopped", "warn": "waiting"}.get(results.result, "kept")
            came.outcome = "live" if go else waits
            look_again(db, version)
        if go:
            make_live(
                db,
                ctx.settings,
                version,
                actor=version.uploaded_by,
                role=version.uploaded_role,
                automatic=True,
            )
        db.commit()


def _drop_same(
    db: Session,
    settings: Settings,
    version: GraphVersion,
    came: GraphArrival,
    same_as: int,
    project: Project | None,
) -> None:
    """The graph has the code of a version that is here already, so it gets none of its own."""
    path = folder(settings, version)
    came.outcome, came.number, came.version_id = "same", same_as, None
    look_again(db, version)
    audit.record(
        db,
        actor=arrivals.ACTOR,
        actor_role=arrivals.ROLE,
        action="graph.same_code",
        entity="project",
        entity_id=str(version.project_id),
        summary=f"The graph that came in for {project.key if project else '?'} has the same code "
        f"as v{same_as}, so it isn't kept",
    )
    db.flush()
    db.delete(version)
    db.commit()
    shutil.rmtree(path, ignore_errors=True)


@jobs.handler("graph_check", on_failure=_check_failed)
def run_check(ctx: jobs.JobContext, payload: dict[str, Any]) -> None:
    settings = ctx.settings
    version_id = uuid.UUID(payload["version_id"])
    with ctx.sessions() as db:
        version = db.get(GraphVersion, version_id)
        if version is None or version.status != GraphStatus.checking:
            return
        project = db.get(Project, version.project_id)
        assert project is not None
        base = folder(settings, version)
        current = choice.compared_with(db, version, live(db, version.project_id))
        live_index = index_path(settings, current) if current else None
        live_number = current.number if current else None
        came = arrivals.of_version(db, version)
        came_info = dict(came.info) if came is not None else None
        code_date = version.code_date
        live_code = (current.number, current.code_date) if current else None
        head_info = (
            project.name,
            version.number,
            version.code_date.isoformat(),
            version.software_version,
            version.notes,
        )
    progress = _Progress(ctx, version_id)
    upload = base / PART
    copy, index = base / COPY, base / INDEX
    try:
        source = reader.locate(upload)
    except reader.GraphFileError as exc:
        _finish_check(ctx, version_id, checks.file_failure(str(exc)), {})
        return
    first = reader.FirstPass()
    builder = Builder(index.with_suffix(".building"))
    try:
        found = f"{source.member} in the zip" if source.member else "graph.json"
        builder.add_nodes(
            reader.first_pass(
                source,
                copy,
                progress.bytes("Reading nodes", source.size),
                settings.max_graph_json_bytes,
                first,
            )
        )
        progress.set("Indexing nodes")
        builder.index_nodes(progress.set)
        builder.add_edges(reader.edges(copy, progress.bytes("Reading edges", first.size)))
        graph_meta = first.metadata
        stats = builder.finish(
            {"graph": graph_meta, "built_at_commit": first.built_at_commit}, progress.set
        )
    except (ijson.JSONError, UnicodeDecodeError) as exc:
        builder.abort()
        copy.unlink(missing_ok=True)
        _finish_check(
            ctx, version_id, checks.file_failure(f"graph.json isn't valid JSON: {exc}"), {}
        )
        return
    except reader.GraphFileError as exc:
        builder.abort()
        copy.unlink(missing_ok=True)
        _finish_check(ctx, version_id, checks.file_failure(str(exc)), {})
        return
    except Exception:
        builder.abort()
        raise
    index.unlink(missing_ok=True)
    index.with_suffix(".building").rename(index)
    progress.set("Checking")
    commit = first.built_at_commit or (came_info or {}).get("commit") or ""
    graphify_version = str(graph_meta.get("graphify_version") or "")
    results = checks.run(
        stats,
        found_in=found,
        json_size=first.size,
        graphify_version=graphify_version,
        schema_version=graph_meta.get("schema_version"),
        built_at_commit=commit,
        new_index=index,
        live_index=live_index,
        live_number=live_number,
    )
    values = {
        "graphify_version": graphify_version[:40],
        "built_at_commit": commit[:80],
        "json_size": first.size,
        "sha256": first.sha256,
        "stats": _summary(stats.as_dict()),
    }
    # The source code that belongs to this graph, when the agent of this project gets it.
    if results.result != "fail":
        from lumina.services import source_code  # noqa: PLC0415

        progress.set("Comparing the source code")
        with ctx.sessions() as db:  # the commit of the graph, for the comparison
            db.get_one(GraphVersion, version_id).built_at_commit = commit[:80]
            db.commit()
        source_code.with_graph(ctx, version_id, results)
    same_as = None
    if came_info is not None:
        arrivals.add_checks(results, came_info, commit, code_date, live_code)
        same_as = _same_code(ctx, version_id, results, first.sha256, live_number)
    if same_as is None:
        _write_map(base, head_info, values)
        upload.unlink(missing_ok=True)
    _finish_check(ctx, version_id, results, values, same_as)


def _same_code(
    ctx: jobs.JobContext,
    version_id: uuid.UUID,
    results: checks.Results,
    sha256: str,
    live_number: int | None,
) -> int | None:
    """The number of the version that has the same code as this graph, if it needs none of its
    own: the newest one before it, live or waiting."""
    with ctx.sessions() as db:
        version = db.get(GraphVersion, version_id)
        before = arrivals.newest_before(db, version) if version else None
        if version is None or before is None:
            return None
        if not arrivals.nothing_new(results.result, version.software_version, before):
            return None
        number, sha_before = before.number, before.sha256
        new_index = index_path(ctx.settings, version)
        old_index = index_path(ctx.settings, before)
        if not _same_source(db, version, before):
            return None
    if sha256 == sha_before:
        return number
    if number == live_number and results.diff is not None:
        diff = results.diff  # the checks compared the two already
    elif old_index.is_file():
        diff = checks.compare(new_index, old_index)
    else:
        return None
    return number if arrivals.unchanged(diff) else None


def _same_source(db: Session, version: GraphVersion, before: GraphVersion) -> bool:
    from lumina.services import source_code  # noqa: PLC0415

    return source_code.same_source(db, version, before)


def _summary(stats: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "nodes", "edges", "files", "functions", "functions_logging", "log_nodes",
        "log_statements", "kinds", "langs", "log_langs", "relations", "log_levels",
        "duplicate_ids", "dangling", "logs_on_files",
    )  # fmt: skip
    return {k: stats[k] for k in keys if k in stats}


def _write_map(base: Path, head_info: tuple[Any, ...], values: dict[str, Any]) -> None:
    project, number, code_date, software, notes = head_info
    graph = GraphIndex(base / INDEX)
    try:
        text = graphmd.render(
            graph,
            graphmd.Header(
                project=project,
                number=number,
                code_date=code_date,
                software_version=software,
                graphify_version=values.get("graphify_version", ""),
                built_at_commit=values.get("built_at_commit", ""),
                notes=notes,
            ),
        )
    finally:
        graph.close()
    (base / MAP).write_text(text, encoding="utf-8")


def set_notes(
    db: Session, settings: Settings, version: GraphVersion, notes: str, *, actor: str, role: str
) -> GraphVersion:
    if version.status in (GraphStatus.receiving, GraphStatus.checking, GraphStatus.deleted):
        raise Conflict("Notes can be added once the graph is checked.")
    version.notes = notes.strip()
    if index_path(settings, version).is_file():
        project = db.get(Project, version.project_id)
        _write_map(
            folder(settings, version),
            (
                project.name if project else "",
                version.number,
                version.code_date.isoformat(),
                version.software_version,
                version.notes,
            ),
            {
                "graphify_version": version.graphify_version,
                "built_at_commit": version.built_at_commit,
            },
        )
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="graph.notes",
        entity="graph_version",
        entity_id=str(version.id),
        summary=f"Notes of graph v{version.number} changed",
    )
    return version


# -- live, roll back, delete -------------------------------------------------------------
def make_live(
    db: Session,
    settings: Settings,
    version: GraphVersion,
    *,
    actor: str,
    role: str,
    confirm_warnings: bool = False,
    override_reason: str = "",
    source: str | None = None,
    automatic: bool = False,
    default: bool | None = None,
) -> GraphVersion:
    """``source``: what the agent gets when the source code doesn't fit this version, ``with`` or
    ``without`` it (services/source_code.py).

    ``default``, when several versions can be live (graphs/choice.py): whether this one is chosen at
    first. False leaves the default as it is. Left out, a new software version becomes the default,
    and a graph that takes the place of another one becomes what that one was. The default itself
    can only be replaced: False for a newer graph of the same software changes nothing."""
    from lumina.services import source_code  # noqa: PLC0415

    if version.status == GraphStatus.live:
        return version
    if version.status not in (GraphStatus.checked, GraphStatus.retired):
        raise Conflict("Only a checked graph can be made live.")
    if not index_path(settings, version).is_file():
        raise Conflict("This version's index is missing; upload the graph again.")
    reason = override_reason.strip()
    # Somebody has read the checks already when people can choose it now.
    known = version.offered and choice.is_on(db)
    if version.result == "fail" and not known:
        if role != AdminRole.lumina_admin:
            raise Forbidden("A check failed, so only the LUMINA Admin can make this version live.")
        if not reason:
            raise Invalid("A check failed: give the reason for making it live anyway.")
    if version.result == "warn" and not (confirm_warnings or reason or known):
        raise Conflict("Some checks warn: confirm that you have read them.")
    code = source_code.at_live(db, settings, version, source, actor=actor, role=role)
    project = db.get(Project, version.project_id)
    # One at a time: which version gives way depends on those that are live now.
    db.execute(select(Project.id).where(Project.id == version.project_id).with_for_update())
    if choice.is_on(db):
        _join(db, version, default, actor=actor, role=role, reason=reason, code=code)
        return version
    if default is False:
        raise Conflict("Only one version can be live: a LUMINA Admin switched the choice off.")
    previous = live(db, version.project_id)
    now = datetime.now(UTC)
    # Those that people could choose before it was switched off: each software is there once.
    software = choice.key(version.software_version)
    for v in db.scalars(
        select(GraphVersion).where(
            GraphVersion.project_id == version.project_id, GraphVersion.offered
        )
    ):
        if v.id == version.id or choice.key(v.software_version) == software:
            v.offered = False
    if previous is not None:
        previous.status = GraphStatus.retired
        previous.retired_at = now
        db.flush()
    rolled_back = previous is not None and previous.number > version.number
    version.status = GraphStatus.live
    version.live_at = now
    version.live_by = actor
    if reason:
        version.override_reason = reason
    if automatic:
        how = "made live automatically: every check passed"
    elif rolled_back:
        how = "made live again (roll back)"
    else:
        how = "made live"
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="graph.rollback" if rolled_back else "graph.live",
        entity="graph_version",
        entity_id=str(version.id),
        summary=f"Graph v{version.number} of {project.key if project else '?'} {how}"
        + (f" (was v{previous.number})" if previous else "")
        + code
        + (f"; checks failed, reason: {reason}" if version.result == "fail" else ""),
        before={"live": previous.number if previous else None},
        after={"live": version.number},
    )
    return version


def _join(
    db: Session,
    version: GraphVersion,
    default: bool | None,
    *,
    actor: str,
    role: str,
    reason: str,
    code: str,
) -> None:
    """The version is one of those that people can choose from now on (graphs/choice.py)."""
    current = live(db, version.project_id)
    was = [v.number for v in choice.offered(db, version.project_id)]
    old = choice.same_software(db, version)
    if default is None:
        default = old is None and not choice.was_live(db, version)
    first = current is None or old is current or default
    now = datetime.now(UTC)
    if first and current is not None:
        current.status, current.retired_at = GraphStatus.retired, now
        current.offered = True
        db.flush()
    if old is not None:
        old.offered, old.retired_at = False, now
    version.status = GraphStatus.live if first else GraphStatus.retired
    version.offered = not first
    version.live_at, version.live_by = now, actor
    if reason:
        version.override_reason = reason
    db.flush()
    project = db.get(Project, version.project_id)
    name = project.key if project else "?"
    software = version.software_version or f"the code of {version.code_date.isoformat()}"
    after = [v.number for v in choice.offered(db, version.project_id)]
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="graph.live",
        entity="graph_version",
        entity_id=str(version.id),
        summary=f"Graph v{version.number} of {name} is live for {software}"
        + (f", in place of v{old.number}" if old else "")
        + (", and the default" if first else "")
        + code
        + (f"; checks failed, reason: {reason}" if version.result == "fail" else ""),
        before={"live": was, "default": current.number if current else None},
        after={"live": after, "default": version.number if first else current and current.number},
    )


def take_out(db: Session, version: GraphVersion, *, actor: str, role: str) -> GraphVersion:
    """People can't choose this version any more. What has started with it goes on with it."""
    db.execute(select(Project.id).where(Project.id == version.project_id).with_for_update())
    db.refresh(version)
    if not choice.is_on(db):
        raise Conflict("Only one version can be live: a LUMINA Admin switched the choice off.")
    if version.status == GraphStatus.live:
        raise Conflict("This is the default. Make another version the default first.")
    if not version.offered:
        return version
    version.offered, version.retired_at = False, datetime.now(UTC)
    project = db.get(Project, version.project_id)
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="graph.taken_out",
        entity="graph_version",
        entity_id=str(version.id),
        summary=f"Graph v{version.number} of {project.key if project else '?'} "
        f"({version.software_version or 'no software version'}) taken out: people can't choose it "
        "any more",
    )
    return version


def delete(
    db: Session, settings: Settings, version: GraphVersion, *, actor: str, role: str
) -> None:
    require_role(role, AdminRole.lumina_admin)
    if version.status == GraphStatus.live:
        raise Conflict("Make another version live before deleting the live one.")
    if version.offered and choice.is_on(db):
        raise Conflict("People can choose this version. Take it out first.")
    if version.status == GraphStatus.checking:
        raise Conflict("Wait until the check has finished.")
    if version.status == GraphStatus.deleted:
        return
    from lumina.services import source_code  # noqa: PLC0415

    source_code.forget(db, version)
    shutil.rmtree(folder(settings, version), ignore_errors=True)
    version.status, version.offered = GraphStatus.deleted, False
    version.deleted_at = datetime.now(UTC)
    version.deleted_by = actor
    version.progress = {}
    project = db.get(Project, version.project_id)
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="graph.deleted",
        entity="graph_version",
        entity_id=str(version.id),
        summary=f"Graph v{version.number} of {project.key if project else '?'} deleted",
    )


# -- investigations ----------------------------------------------------------------------
def for_turn(
    db: Session, settings: Settings, inv: Investigation
) -> tuple[GraphVersion | None, str]:
    """The graph version a turn uses, and a note when it changed.

    An investigation keeps the version that was live when it started, or that was chosen. If that
    version was deleted (or it started before the project had a graph), the turn uses the live
    one, and the note says so.
    """
    current = db.get(GraphVersion, inv.graph_version_id) if inv.graph_version_id else None
    note = ""
    usable = (
        current is not None
        and current.status != GraphStatus.deleted
        and index_path(settings, current).is_file()
    )
    if not usable:
        replacement = choice.same_software(db, current) if current is not None else None
        replacement = replacement or live(db, inv.project_id)
        if replacement is not None and not index_path(settings, replacement).is_file():
            replacement = None
        if current is not None and current.status == GraphStatus.deleted:
            when = current.deleted_at.date().isoformat() if current.deleted_at else "?"
            note = f"Graph v{current.number} was deleted on {when}. " + (
                f"This turn uses the live graph {label(replacement)}."
                if replacement
                else "The project has no live graph now, so this turn has none."
            )
        elif replacement is not None and current is None:
            note = f"The project has a code graph now: this turn uses {label(replacement)}."
        if replacement is not None:
            inv.graph_version_id = replacement.id
        current = replacement
    return current, note


def describe(version: GraphVersion | None) -> dict[str, Any] | None:
    if version is None:
        return None
    return {
        "id": str(version.id),
        "number": version.number,
        "status": version.status,
        "code_date": version.code_date.isoformat(),
        "software_version": version.software_version,
        "built_at_commit": version.built_at_commit,
        "graphify_version": version.graphify_version,
        "live_at": version.live_at.isoformat() if version.live_at else None,
        "deleted_at": version.deleted_at.isoformat() if version.deleted_at else None,
        "label": label(version),
    }


def stats_json(version: GraphVersion) -> str:
    return json.dumps(version.stats or {})
