"""The source code of a project for the agent (docs/21): the switch, the folder, LUMINA's copies.

A LUMINA Admin decides for each project if the agent gets only the code graph, or the source code
too. LUMINA then keeps a copy of the source code with each version of the code graph, so graph and
code always fit together, also when the folder on the server moves on. A copy is taken

- when an admin has a folder checked: it waits until they turn the source code on (``check``);
- with every new graph while it is on (``with_graph``): when the folder has other code than the
  new graph, the graph gets a warning and waits for a person;
- when someone takes the source code of a version again (``take_again``).

What a turn of an investigation gets is ``for_turn``. The switch and the folders that stay out are
asked for at each step of the agent (``gate``), so turning it off counts at once.
"""

import getpass
import logging
import os
import re
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, sessionmaker

from lumina import audit, jobs
from lumina.config import Settings
from lumina.errors import Conflict, Forbidden, Invalid
from lumina.graphs import arrivals, checks, choice
from lumina.graphs import service as graphs
from lumina.home import LAYOUT
from lumina.models import (
    AdminRole,
    GraphStatus,
    GraphVersion,
    Project,
    SourceCopy,
    SourceSettings,
    SourceStatus,
)
from lumina.source import build, store
from lumina.source.folder import CantRead, is_out

log = logging.getLogger("lumina.source")

AREA = "Source code"  # its part of a graph's checks
SAME, FOLDER = "Same code as the graph", "Folder"
SYSTEM = ("/etc", "/proc", "/sys", "/dev", "/run", "/boot", "/root")
MOST_LEFT_OUT = 2_000


# -- reading -------------------------------------------------------------------------------------
def settings_of(db: Session, project_id: uuid.UUID) -> SourceSettings:
    """What was decided for the project; the defaults when nobody did (not in the session)."""
    return db.get(SourceSettings, project_id) or SourceSettings(
        project_id=project_id, is_on=False, folder="", left_out=[], changed_by="", changed_at=None
    )


def path_of(settings: Settings, version: GraphVersion, copy: SourceCopy) -> Path:
    return graphs.folder(settings, version) / f"source-{copy.id}.sqlite"


def used(db: Session, version_id: uuid.UUID) -> SourceCopy | None:
    """The copy that agents read with this version of the graph."""
    return db.scalar(
        select(SourceCopy).where(
            SourceCopy.version_id == version_id, SourceCopy.status == SourceStatus.used
        )
    )


def not_used(db: Session, version_id: uuid.UUID) -> SourceCopy | None:
    """The newest check of the version that nobody took over yet."""
    return db.scalar(
        select(SourceCopy)
        .where(SourceCopy.version_id == version_id, SourceCopy.status != SourceStatus.used)
        .order_by(SourceCopy.created_at.desc())
        .limit(1)
    )


@dataclass
class Brief:
    """How a project stands, for the lists of LUMINA Admin."""

    on: bool
    lines: int = 0  # 0 with it on: the live graph has no copy
    fits: bool = True


def briefs(db: Session, live: dict[uuid.UUID, GraphVersion]) -> dict[uuid.UUID, Brief]:
    """By project, for those where it is on."""
    on = {p for (p,) in db.execute(select(SourceSettings.project_id).where(SourceSettings.is_on))}
    out = {p: Brief(True) for p in on}
    ids = [v.id for v in live.values() if v.project_id in on]
    for project_id, lines, fits in db.execute(
        select(
            SourceCopy.project_id, SourceCopy.found["lines"].as_integer(), SourceCopy.fits
        ).where(SourceCopy.version_id.in_(ids), SourceCopy.status == SourceStatus.used)
    ):
        out[project_id] = Brief(True, lines or 0, bool(fits))
    return out


def of_versions(db: Session, project_id: uuid.UUID) -> dict[uuid.UUID, str]:
    """Version -> yes | other (used although it doesn't fit) | waits (it doesn't fit, nobody has
    decided) | checking."""
    words = {SourceStatus.ready: "waits", SourceStatus.checking: "checking"}
    out: dict[uuid.UUID, str] = {}
    for version_id, status, fits in db.execute(
        select(SourceCopy.version_id, SourceCopy.status, SourceCopy.fits)
        .where(SourceCopy.project_id == project_id)
        .order_by(SourceCopy.created_at)
    ):
        if status == SourceStatus.used:
            out[version_id] = "yes" if fits else "other"
        elif status in words and out.get(version_id) not in ("yes", "other"):
            out[version_id] = words[SourceStatus(status)]
    return out


def copies(db: Session, settings: Settings, project_id: uuid.UUID) -> list[tuple[int, int]]:
    """(number of the graph version, bytes) of all copies, the newest version first."""
    out = []
    for copy, version in db.execute(
        select(SourceCopy, GraphVersion)
        .join(GraphVersion, GraphVersion.id == SourceCopy.version_id)
        .where(SourceCopy.project_id == project_id, SourceCopy.status == SourceStatus.used)
        .order_by(GraphVersion.number.desc())
    ):
        path = path_of(settings, version, copy)
        out.append((version.number, path.stat().st_size if path.is_file() else 0))
    return out


def runs_as() -> str:
    """The user LUMINA runs as: an admin has to give this one the right to read."""
    try:
        return getpass.getuser()
    except (KeyError, OSError):
        return str(os.getuid())


# -- the folder ----------------------------------------------------------------------------------
def check_folder(settings: Settings, text: str) -> str:
    """The path as it is kept, or what is wrong with it."""
    folder = text.strip()
    if not folder:
        raise Invalid("Which folder? Write its whole path, for example /data/src/infotainment.")
    if not folder.startswith("/"):
        raise Invalid("Write the whole path. It starts with /")
    if not folder.isprintable() or len(folder) > 2_000 or ".." in folder.split("/"):
        raise Invalid("This is no path that LUMINA can use.")
    folder = re.sub(r"/+", "/", folder).rstrip("/")
    try:
        real = Path(folder or "/").resolve()
    except (OSError, RuntimeError):
        raise Invalid("This is no path that LUMINA can use.") from None
    home = settings.home.resolve()
    if real == Path("/") or home.is_relative_to(real):
        raise Invalid("LUMINA's own data is in this folder. Give the folder of the source code.")
    if any(real.is_relative_to(home / part) for part in LAYOUT):
        raise Invalid("This folder is LUMINA's own data, not source code.")
    if any(real == Path(p) or real.is_relative_to(p) for p in SYSTEM):
        raise Invalid("This folder belongs to the system of the server, not to source code.")
    return folder


def _folders(left_out: Iterable[str]) -> list[str]:
    """Folders in their normal form, without those that are in another one of them."""
    out = set()
    for f in left_out:
        f = str(f).strip().strip("/")
        if f and ".." not in f.split("/"):
            out.add(f + "/")
    if len(out) > MOST_LEFT_OUT:
        raise Invalid("Too many folders. Untick the folder above them instead.")
    return sorted(f for f in out if not is_out(f[:-1], out - {f}))


# -- the switch ----------------------------------------------------------------------------------
def _lock(db: Session, project: Project) -> SourceSettings:
    db.execute(select(Project.id).where(Project.id == project.id).with_for_update())
    row = db.get(SourceSettings, project.id, with_for_update=True)
    if row is None:
        row = SourceSettings(project_id=project.id, is_on=False, folder="", left_out=[])
        db.add(row)
        db.flush()
    return row


def _admin(role: str) -> None:
    if role != AdminRole.lumina_admin:
        raise Forbidden("Only the LUMINA Admin decides if the agent gets the source code.")


def _live(db: Session, project: Project) -> GraphVersion:
    version = graphs.live(db, project.id)
    if version is None:
        raise Conflict("The project needs a code graph first: the agent finds the code with it.")
    return version


def check(
    db: Session, settings: Settings, project: Project, folder: str, *, actor: str, role: str
) -> SourceCopy:
    """Read the folder, compare it with the live graph and make a copy, in the background."""
    _admin(role)
    version = _live(db, project)
    folder = check_folder(settings, folder)
    row = _lock(db, project)
    if not row.is_on:
        row.folder = folder
    return _start(db, settings, project, version, folder, row.left_out or [], actor)


def _start(
    db: Session,
    settings: Settings,
    project: Project,
    version: GraphVersion,
    folder: str,
    left_out: list[str],
    actor: str,
) -> SourceCopy:
    drop(db, settings, version, SourceStatus.checking, SourceStatus.ready, SourceStatus.failed)
    copy = SourceCopy(
        id=uuid.uuid4(),
        project_id=project.id,
        version_id=version.id,
        status=SourceStatus.checking,
        folder=folder,
        left_out=left_out,
        found={},
        progress={"stage": "read"},
        asked_by=actor,
    )
    db.add(copy)
    db.flush()
    jobs.enqueue(db, "source_check", {"copy_id": str(copy.id)})
    return copy


def turn_on(
    db: Session,
    settings: Settings,
    project: Project,
    copy_id: uuid.UUID,
    left_out: list[str],
    *,
    reason: str = "",
    actor: str,
    role: str,
) -> None:
    """The agent gets the source code from now on: the copy that was just checked, or the one that
    LUMINA kept when it was turned off."""
    _admin(role)
    version = _live(db, project)
    row = _lock(db, project)
    copy = db.get(SourceCopy, copy_id)
    if copy is None or copy.version_id != version.id:
        raise Conflict("The live code graph has changed since. Check the folder again.")
    if copy.status not in (SourceStatus.ready, SourceStatus.used):
        raise Conflict("Wait until the folder is checked.")
    reason = " ".join(reason.split())[:2_000]
    if not copy.fits and copy.status != SourceStatus.used and not reason:
        raise Invalid("Say why it is turned on although the code doesn't fit the graph.")
    before = {"on": row.is_on, "folder": row.folder, "left_out": row.left_out or []}
    copy.reason = reason or copy.reason
    _use(db, settings, version, copy)
    row.is_on, row.folder, row.left_out = True, copy.folder, _folders(left_out)
    row.changed_by, row.changed_at = actor, datetime.now(UTC)
    _tidy(db, copy, row.left_out)
    for v in graphs.versions(db, project):
        _rewrite(v, used(db, v.id))
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="source_code.on",
        entity="project",
        entity_id=str(project.id),
        summary=f"Source code turned on for {project.key} (graph v{version.number})"
        + ("" if copy.fits else f", although it doesn't fit the graph; reason: {reason}"),
        before=before,
        after={"on": True, "folder": row.folder, "left_out": row.left_out},
    )


def set_folders(
    db: Session,
    settings: Settings,
    project: Project,
    left_out: list[str],
    *,
    actor: str,
    role: str,
) -> bool:
    """Which folders the agent must not see. It counts from its next step on. True when LUMINA has
    to take a new copy first, because a folder came back that isn't in the one it has."""
    _admin(role)
    row = _lock(db, project)
    if not row.is_on:
        raise Conflict("The source code is off.")
    before, now = row.left_out or [], _folders(left_out)
    if now == before:
        return False
    row.left_out, row.changed_by, row.changed_at = now, actor, datetime.now(UTC)
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="source_code.folders",
        entity="project",
        entity_id=str(project.id),
        summary=f"Source code of {project.key}: "
        + (
            f"{len(now)} folder{'s' * (len(now) != 1)} stay{'s' * (len(now) == 1)} out"
            if now
            else "no folder stays out"
        ),
        before={"left_out": before},
        after={"left_out": now},
    )
    version = graphs.live(db, project.id)
    copy = used(db, version.id) if version else None
    if version is None or copy is None:
        return False
    if any(f not in now and not is_out(f[:-1], set(now)) for f in copy.left_out or []):
        _start(db, settings, project, version, row.folder, now, actor)
        return True
    _tidy(db, copy, now)
    return False


def turn_off(
    db: Session,
    settings: Settings,
    project: Project,
    *,
    delete_copies: bool = False,
    actor: str,
    role: str,
) -> None:
    """The agent gets only the code graph again, also in investigations that are running."""
    _admin(role)
    row = _lock(db, project)
    if not row.is_on and not delete_copies:
        return
    was = row.is_on
    row.is_on, row.changed_by, row.changed_at = False, actor, datetime.now(UTC)
    for version in graphs.versions(db, project):
        kinds = [SourceStatus.checking, SourceStatus.ready, SourceStatus.failed]
        if delete_copies:
            kinds.append(SourceStatus.used)
        drop(db, settings, version, *kinds)
        _rewrite(version, None)
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="source_code.off",
        entity="project",
        entity_id=str(project.id),
        summary=f"Source code turned off for {project.key}"
        + (", and LUMINA's copies deleted" if delete_copies else ""),
        before={"on": was},
        after={"on": False, "copies_deleted": delete_copies},
    )


def drop(db: Session, settings: Settings, version: GraphVersion, *status: str) -> int:
    """Delete the version's copies with this status, the files too. Returns how many."""
    rows = list(
        db.scalars(
            select(SourceCopy).where(
                SourceCopy.version_id == version.id, SourceCopy.status.in_(status)
            )
        )
    )
    for copy in rows:
        # An agent that has it open reads on until its next step asks if it still may.
        path_of(settings, version, copy).unlink(missing_ok=True)
        db.delete(copy)
    db.flush()
    return len(rows)


def _use(db: Session, settings: Settings, version: GraphVersion, copy: SourceCopy) -> None:
    if copy.status == SourceStatus.used:
        return
    drop(db, settings, version, SourceStatus.used)
    copy.status = SourceStatus.used
    db.flush()


def _tidy(db: Session, copy: SourceCopy, left_out: list[str]) -> None:
    """What the agent must not see leaves the copy too. Until that is done, ``gate`` keeps it from
    the agent."""
    if set(left_out) - set(copy.left_out or []):
        jobs.enqueue(db, "source_tidy", {"copy_id": str(copy.id)})


# -- the job -------------------------------------------------------------------------------------
def _tick(sessions: sessionmaker[Session], copy_id: uuid.UUID) -> build.Tick:
    def tick(stage: str, done: int, total: int) -> None:
        with sessions() as db:
            here = db.execute(
                update(SourceCopy)
                .where(SourceCopy.id == copy_id, SourceCopy.status == SourceStatus.checking)
                .values(progress={"stage": stage, "done": done, "total": total})
            )
            db.commit()
        if not here.rowcount:  # type: ignore[attr-defined]
            raise build.Stopped

    return tick


def _run(ctx: jobs.JobContext, copy_id: uuid.UUID) -> SourceCopy | None:
    """Read the folder into the copy. None: someone started another check. The row comes back
    ``ready`` or ``failed``."""
    with ctx.sessions() as db:
        copy = db.get(SourceCopy, copy_id)
        version = db.get(GraphVersion, copy.version_id) if copy else None
        if copy is None or version is None or copy.status != SourceStatus.checking:
            return None
        path, index = path_of(ctx.settings, version, copy), graphs.index_path(ctx.settings, version)
        folder, left_out = Path(copy.folder), frozenset(copy.left_out or [])
        commit = version.built_at_commit
        _sweep(db, ctx.settings, version)
    values: dict[str, Any]
    try:
        found = build.make(
            folder,
            index,
            path,
            graph_commit=commit,
            left_out=left_out,
            tick=_tick(ctx.sessions, copy_id),
        )
        values = {"status": SourceStatus.ready, "found": found.as_dict(), "fits": found.fits}
    except build.Stopped:
        return None
    except CantRead as exc:
        values = {"status": SourceStatus.failed, "error_kind": exc.kind, "error": str(exc)}
    with ctx.sessions() as db:
        done = db.execute(
            update(SourceCopy)
            .where(SourceCopy.id == copy_id, SourceCopy.status == SourceStatus.checking)
            .values(progress={}, copied_at=datetime.now(UTC), **values)
        )
        db.commit()
        if not done.rowcount:  # type: ignore[attr-defined]
            path.unlink(missing_ok=True)
            return None
        return db.get(SourceCopy, copy_id)


def _sweep(db: Session, settings: Settings, version: GraphVersion) -> None:
    """Files of copies that are not in the database any more, after a stop at a bad moment."""
    rows = select(SourceCopy.id).where(SourceCopy.version_id == version.id)
    # ``.new``: ``tidy`` may be writing one right now.
    known = {f"source-{i}.sqlite{end}" for i in db.scalars(rows) for end in ("", ".new")}
    for path in graphs.folder(settings, version).glob("source-*.sqlite*"):
        if path.name not in known:
            path.unlink(missing_ok=True)


def _failed(ctx: jobs.JobContext, payload: dict[str, Any], error: str) -> None:
    with ctx.sessions() as db:
        db.execute(
            update(SourceCopy)
            .where(
                SourceCopy.id == uuid.UUID(payload["copy_id"]),
                SourceCopy.status == SourceStatus.checking,
            )
            .values(status=SourceStatus.failed, error_kind="job", error=error[:500], progress={})
        )
        db.commit()


@jobs.handler("source_check", on_failure=_failed)
def run_check(ctx: jobs.JobContext, payload: dict[str, Any]) -> None:
    copy = _run(ctx, uuid.UUID(payload["copy_id"]))
    if copy is None:
        return
    with ctx.sessions() as db:
        project = db.get(Project, copy.project_id)
        if project is None:
            return
        row = _lock(db, project)
        copy = db.get(SourceCopy, copy.id)
        version = db.get(GraphVersion, copy.version_id) if copy else None
        if copy is None or version is None:
            return
        if row.is_on:
            if copy.fits:
                _use(db, ctx.settings, version, copy)
                row.folder = copy.folder
                _tidy(db, copy, row.left_out or [])
            _tell_version(db, ctx.settings, version, copy)
        db.commit()
    jobs.wake()


@jobs.handler("source_tidy")
def tidy(ctx: jobs.JobContext, payload: dict[str, Any]) -> None:
    """Take the folders that stay out from a copy. A new file takes the old one's place, so an
    agent that reads the old one isn't disturbed."""
    with ctx.sessions() as db:
        copy = db.get(SourceCopy, uuid.UUID(payload["copy_id"]))
        version = db.get(GraphVersion, copy.version_id) if copy else None
        if copy is None or version is None or copy.status != SourceStatus.used:
            return
        left_out = sorted(
            {*(copy.left_out or []), *(settings_of(db, copy.project_id).left_out or [])}
        )
        path = path_of(ctx.settings, version, copy)
        if not path.is_file():
            return
        db.commit()
        digest, files, lines = store.without(path, frozenset(left_out))
        copy = db.get(SourceCopy, copy.id, with_for_update=True)
        if copy is None:
            path.unlink(missing_ok=True)
            return
        copy.left_out = _folders(left_out)
        copy.found = {
            **copy.found,
            "digest": digest,
            "files": files,
            "lines": lines,
            "size": path.stat().st_size,
        }
        db.commit()


# -- with the versions of the graph --------------------------------------------------------------
def _places(copy: SourceCopy) -> str:
    f = copy.found or {}
    return (
        f"{f.get('on_line', 0):,} of the {f.get('statements', 0):,} {f.get('what', '')} in the "
        f"graph are on their line"
    )


def _add_checks(results: checks.Results, copy: SourceCopy) -> None:
    if copy.status == SourceStatus.failed:
        results.add(AREA, FOLDER, "warn", copy.error)
        return
    f = copy.found or {}
    commit, graph = str(f.get("commit") or ""), str(f.get("graph_commit") or "")
    if copy.fits:
        same = " Folder and graph have the same commit." if f.get("same_commit") else ""
        results.add(AREA, SAME, "pass", f"{_places(copy)}.{same}")
    else:
        other = ""
        if f.get("same_commit") is False:
            other = f" The folder has commit {commit[:7]}, the graph was made from {graph[:7]}."
        places = f"Only {_places(copy)}" if f.get("on_line") else f"None {_places(copy)[2:]}"
        results.add(AREA, SAME, "warn", f"{places} in {copy.folder}.{other}")
    results.add(
        AREA,
        FOLDER,
        "pass",
        f"LUMINA can read it: {f.get('files', 0):,} files, {f.get('lines', 0):,} lines.",
    )


def with_graph(ctx: jobs.JobContext, version_id: uuid.UUID, results: checks.Results) -> None:
    """A new graph is being checked: take the source code that belongs to it, and say in the checks
    if it fits. Nothing while the source code is off."""
    with ctx.sessions() as db:
        version = db.get_one(GraphVersion, version_id)
        project = db.get_one(Project, version.project_id)
        row = settings_of(db, project.id)
        if not row.is_on:
            return
        # A job that starts again after a stop starts over here too.
        drop(db, ctx.settings, version, *SourceStatus)
        copy = SourceCopy(
            id=uuid.uuid4(),
            project_id=project.id,
            version_id=version.id,
            status=SourceStatus.checking,
            folder=row.folder,
            left_out=row.left_out or [],
            found={},
            progress={"stage": "read"},
            asked_by=version.uploaded_by,
        )
        db.add(copy)
        db.commit()
        copy_id = copy.id
    done = _run(ctx, copy_id)
    if done is None:  # turned off in the meantime
        return
    _add_checks(results, done)
    if done.fits:
        with ctx.sessions() as db:
            db.execute(
                update(SourceCopy)
                .where(SourceCopy.id == copy_id, SourceCopy.status == SourceStatus.ready)
                .values(status=SourceStatus.used)
            )
            db.commit()


def same_source(db: Session, version: GraphVersion, before: GraphVersion) -> bool:
    """Is there nothing new in the source code of ``version``, for a graph that has nothing new?
    A changed number or condition doesn't show in the graph."""
    new = used(db, version.id)
    if new is None:  # off, or the folder doesn't fit: nothing that would be worth a version
        return True
    old = used(db, before.id)
    return old is not None and (old.found or {}).get("digest") == (new.found or {}).get("digest")


def at_live(
    db: Session,
    settings: Settings,
    version: GraphVersion,
    choice: str | None,
    *,
    actor: str,
    role: str,
) -> str:
    """The version goes live. Its source code doesn't fit: ``choice`` says what the agent gets,
    ``with`` or ``without`` it. Returns what the audit log says about it."""
    copy = not_used(db, version.id)
    if copy is None:
        return ""
    if copy.status == SourceStatus.checking:
        raise Conflict("LUMINA is comparing the source code with this graph. Wait a moment.")
    if choice != "with":
        drop(db, settings, version, SourceStatus.ready, SourceStatus.failed)
        return "" if used(db, version.id) else ", without source code"
    _admin(role)
    if copy.status != SourceStatus.ready:
        raise Conflict("There is no source code for this version.")
    copy.reason = f"Chosen when v{version.number} went live"
    _use(db, settings, version, copy)
    _tidy(db, copy, settings_of(db, version.project_id).left_out or [])
    return ", with source code that doesn't fit the graph"


def take_again(
    db: Session, settings: Settings, project: Project, version: GraphVersion, *, actor: str
) -> SourceCopy:
    """The folder has the right code now: read it again for this version. When it fits, a graph
    that waited only for that goes live."""
    row = _lock(db, project)
    if not row.is_on:
        raise Conflict("The source code is off for this project.")
    if version.status not in (GraphStatus.checked, GraphStatus.live, GraphStatus.retired):
        raise Conflict("Wait until the graph is checked.")
    now = not_used(db, version.id)
    if now is not None and now.status == SourceStatus.checking:
        return now
    return _start(db, settings, project, version, row.folder, row.left_out or [], actor)


def _rewrite(version: GraphVersion, copy: SourceCopy | None) -> None:
    """What the version's checks say about the source code; nothing without a copy."""
    if version.result is None:
        return
    results = checks.Results([i for i in version.checks or [] if i.get("area") != AREA])
    if copy is not None:
        _add_checks(results, copy)
    version.checks, version.result = results.items, results.result


def _tell_version(db: Session, settings: Settings, version: GraphVersion, copy: SourceCopy) -> None:
    """The checks of a version say what the newest look at the folder showed."""
    if copy.status != SourceStatus.used and used(db, version.id) is not None:
        return  # its own copy stays, so nothing changed for it
    before = version.result
    _rewrite(version, copy)
    if version.status != GraphStatus.checked or before == "pass" or version.result != "pass":
        return
    if version.make_live_if_pass and arrivals.may_go_live(
        db,
        version,
        choice.compared_with(db, version, graphs.live(db, version.project_id)),
    ):
        came = arrivals.of_version(db, version)
        if came is not None:
            came.outcome = "live"
        graphs.make_live(
            db,
            settings,
            version,
            actor=version.uploaded_by,
            role=version.uploaded_role,
            automatic=True,
        )


def forget(db: Session, version: GraphVersion) -> None:
    """The version's files are deleted, its copies with them."""
    db.execute(delete(SourceCopy).where(SourceCopy.version_id == version.id))


# -- what a turn gets ----------------------------------------------------------------------------
OFF = (
    "A LUMINA Admin decided that the agent gets only the code graph of this project, not its "
    "source code"
)
NO_COPY = "LUMINA has no source code that belongs to this version of the code graph"
NO_GRAPH = "This project has no code graph, and the source code comes with it"


@dataclass
class Given:
    """The source code for one turn."""

    project_id: uuid.UUID
    path: Path
    version_number: int
    software: str
    fits: bool
    found: dict[str, Any]
    copied_at: datetime | None

    @property
    def commit(self) -> str:
        return str(self.found.get("commit") or "")

    @property
    def lines(self) -> int:
        return int(self.found.get("lines") or 0)

    def record(self) -> dict[str, Any]:
        """What the report and the trace keep."""
        return {
            "graph": self.version_number,
            "commit": self.commit,
            "software": self.software,
            "fits": self.fits,
            "statements": int(self.found.get("statements") or 0),
            "on_line": int(self.found.get("on_line") or 0),
            "what": str(self.found.get("what") or ""),
            "lines": self.lines,
            "digest": str(self.found.get("digest") or "")[:16],
        }


def for_turn(
    db: Session, settings: Settings, version: GraphVersion | None
) -> tuple[Given | None, str]:
    """The source code that the agent gets with this version of the graph, or why it gets none."""
    if version is None:
        return None, NO_GRAPH
    if not settings_of(db, version.project_id).is_on:
        return None, OFF
    copy = used(db, version.id)
    if copy is None or not (path := path_of(settings, version, copy)).is_file():
        return None, NO_COPY
    return (
        Given(
            version.project_id,
            path,
            version.number,
            version.software_version,
            bool(copy.fits),
            dict(copy.found or {}),
            copy.copied_at,
        ),
        "",
    )


def gate(sessions: sessionmaker[Session], given: Given) -> frozenset[str] | None:
    """Asked at each step: the folders that stay out now, or None when the agent may not read the
    source code of this project any more."""
    with sessions() as db:
        row = db.get(SourceSettings, given.project_id)
        return frozenset(row.left_out or []) if row is not None and row.is_on else None


def has_copy(db: Session, version_ids: Iterable[uuid.UUID]) -> set[uuid.UUID]:
    """Of these graph versions, the ones whose agents get the source code now."""
    ids = list(version_ids)
    if not ids:
        return set()
    return set(
        db.scalars(
            select(SourceCopy.version_id)
            .join(SourceSettings, SourceSettings.project_id == SourceCopy.project_id)
            .where(
                SourceCopy.version_id.in_(ids),
                SourceCopy.status == SourceStatus.used,
                SourceSettings.is_on,
            )
        )
    )
