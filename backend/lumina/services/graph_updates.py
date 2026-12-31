"""Code graphs that come in by themselves (docs/08, F-41).

The job that builds a project's graph puts it into that project's folder on this server
(``new-graphs/<KEY>``). LUMINA looks there every few minutes, moves a finished file into its own
data, checks it, and makes it live when every check passes. Nothing is ever overwritten: each graph
becomes a version, and the live one stays until the new one is fine.

Switched off until the LUMINA Admin turns it on. While it is off, nobody looks into the folders.

The folder belongs to both programs, so nothing in it is trusted: only ordinary files are taken,
links are not followed, and a file counts as finished only when it has rested for a minute.
"""

import errno
import logging
import os
import shutil
import stat
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from lumina import audit, jobs
from lumina.config import Settings
from lumina.errors import Conflict, Invalid
from lumina.graphs import arrivals, choice
from lumina.graphs import service as graphs
from lumina.models import (
    AppSetting,
    GraphArrival,
    GraphInbox,
    GraphStatus,
    GraphVersion,
    Job,
    JobStatus,
    Project,
    ProjectStatus,
)

log = logging.getLogger("lumina.graph_updates")

KEY = "graph_updates"  # in app_settings: {"on": true}
LOOK_MINUTES = 10
REST_SECONDS = 60  # a file that changed less than this long ago is still being written
SLOW_SECONDS = 3600  # a zip without its end is waited for this long, then taken as it is
QUIET_DAYS = (1, 3, 7, 14)
SHOWN = 50  # rows of "What came in"


# -- the switch --------------------------------------------------------------------------
def is_on(db: Session) -> bool:
    row = db.get(AppSetting, KEY)
    return bool(row is not None and isinstance(row.value, dict) and row.value.get("on"))


def switch(db: Session, settings: Settings, on: bool, *, actor: str, role: str) -> None:
    before = is_on(db)
    if before == on:
        return
    row = db.get(AppSetting, KEY)
    if row is None:
        db.add(AppSetting(key=KEY, value={"on": on}))
    else:
        row.value = {"on": on}
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="graph_updates.on" if on else "graph_updates.off",
        entity="settings",
        entity_id=KEY,
        summary=f"New code graphs from {settings.incoming_graphs_dir} switched "
        f"{'on' if on else 'off'}",
        before={"on": before},
        after={"on": on},
    )


# -- the folder --------------------------------------------------------------------------
@dataclass
class Found:
    """A graph in a project's folder."""

    path: Path
    size: int
    changed: float
    ready: bool

    @property
    def name(self) -> str:
        return self.path.name


@dataclass
class Folder:
    """What is in a project's folder now."""

    path: Path
    files: list[Found] = field(default_factory=list)  # oldest first
    left: list[str] = field(default_factory=list)  # names LUMINA doesn't take
    problem: str = ""

    @property
    def next(self) -> Found | None:
        return next((f for f in self.files if f.ready), None)


def folder_of(settings: Settings, project: Project) -> Path:
    return settings.incoming_graphs_dir / project.key


def scan(settings: Settings, project: Project) -> Folder:
    """Look into the project's folder. Changes nothing, except that a missing folder is made."""
    folder = Folder(folder_of(settings, project))
    try:
        folder.path.mkdir(parents=True, exist_ok=True)
        if not stat.S_ISDIR(folder.path.lstat().st_mode):
            folder.problem = f"{folder.path} is a link. It has to be a folder."
            return folder
        entries = [(e, e.stat(follow_symlinks=False)) for e in os.scandir(folder.path)]
        if not os.access(folder.path, os.W_OK | os.X_OK):
            folder.problem = (
                f"LUMINA can read {folder.path} but not take files out of it. Give the user "
                "LUMINA runs as the right to write there."
            )
            return folder
    except OSError as exc:
        folder.problem = f"LUMINA can't look into {folder.path}: {exc.strerror or exc}."
        return folder
    for entry, info in sorted(entries, key=lambda e: (e[1].st_mtime, e[0].name)):
        name = entry.name
        if not name.isprintable():  # also names that aren't UTF-8
            folder.left.append(ascii(name))
            continue
        if name.startswith(".") or name == arrivals.INFO:
            continue
        if not stat.S_ISREG(info.st_mode):
            folder.left.append(name)
        elif name.lower().endswith((".zip", ".json")):
            found = Found(folder.path / name, info.st_size, info.st_mtime, ready=False)
            refused = _refused(settings, found)
            if refused:
                folder.problem = folder.problem or refused
            else:
                found.ready = _finished(found)
                folder.files.append(found)
        elif name.lower().endswith(".part") and _age(info.st_mtime) < SLOW_SECONDS:
            folder.files.append(Found(folder.path / name, info.st_size, info.st_mtime, ready=False))
        else:
            folder.left.append(name)
    return folder


def _age(changed: float) -> float:
    return abs(time.time() - changed)


def _refused(settings: Settings, found: Found) -> str:
    if found.size > settings.max_graph_upload_bytes:
        gb = settings.max_graph_upload_bytes / 1024**3
        return f"{found.name} is bigger than {gb:.0f} GB, the limit for a graph. It stays there."
    if not os.access(found.path, os.R_OK):
        return (
            f"LUMINA may not read {found.path}. The job that puts it there has to make it "
            "readable (chmod 644)."
        )
    return ""


def _finished(found: Found) -> bool:
    """Files should come in under the name .part and be renamed when they are complete. This
    catches the ones that are written in place."""
    age = _age(found.changed)
    if found.size == 0 or age < REST_SECONDS:
        return False
    if found.name.lower().endswith(".zip") and age < SLOW_SECONDS:
        # The end of a zip is written last. After an hour the check says what is wrong with it.
        try:
            return zipfile.is_zipfile(found.path)
        except OSError:
            return False
    return True


# -- looking -----------------------------------------------------------------------------
def _projects(db: Session) -> list[Project]:
    return list(
        db.scalars(select(Project).where(Project.deleted_at.is_(None)).order_by(Project.name))
    )


def inbox_of(db: Session, project: Project, lock: bool = False) -> GraphInbox:
    query = select(GraphInbox).where(GraphInbox.project_id == project.id)
    row = db.scalar(query.with_for_update() if lock else query)
    if row is not None:
        return row
    # Two at once: the project's row decides who makes it.
    db.execute(select(Project.id).where(Project.id == project.id).with_for_update())
    row = db.scalar(query)
    if row is None:
        row = GraphInbox(project_id=project.id)
        db.add(row)
        db.flush()
    return row


def _taking(db: Session, project: Project) -> bool:
    return bool(
        db.scalar(
            select(func.count(Job.id)).where(
                Job.kind == "graph_take",
                Job.status.in_([JobStatus.queued, JobStatus.running]),
                Job.payload["project_id"].as_string() == str(project.id),
            )
        )
    )


def _checking(db: Session, project: Project) -> GraphVersion | None:
    """The graph that is being checked, also one that a person uploaded: one at a time, so each is
    compared with the live graph as it is when its turn comes."""
    return db.scalar(
        select(GraphVersion)
        .where(GraphVersion.project_id == project.id, GraphVersion.status == GraphStatus.checking)
        .order_by(GraphVersion.number)
        .limit(1)
    )


def look(db: Session, settings: Settings, project: Project) -> bool:
    """Look into the project's folder now. True when a graph lies there that isn't taken yet, or not
    complete yet. Commits."""
    if project.status != ProjectStatus.active:
        return False
    inbox = inbox_of(db, project, lock=True)
    inbox.looked_at = datetime.now(UTC)
    folder = scan(settings, project)
    waiting = folder.next is not None or _half_taken(db, project) is not None
    if waiting and not _taking(db, project) and _checking(db, project) is None:
        jobs.enqueue(db, "graph_take", {"project_id": str(project.id)})
    db.commit()
    jobs.wake()
    return bool(folder.files)


def look_now(db: Session, settings: Settings, project: Project) -> None:
    """Someone pressed the button."""
    if not is_on(db):
        raise Conflict("The LUMINA Admin has switched this off: upload the graph by hand.")
    if project.status != ProjectStatus.active:
        raise Conflict("The project is locked, so no graph is taken for it.")
    look(db, settings, project)


def look_everywhere(sessions: sessionmaker[Session], settings: Settings) -> bool:
    """Look into every project's folder. True when one has a graph that isn't taken yet."""
    with sessions() as db:
        if not is_on(db):
            return False
        ids = [p.id for p in _projects(db)]
    more = False
    for project_id in ids:
        try:
            with sessions() as db:
                project = db.get(Project, project_id)
                if project is not None:
                    more = look(db, settings, project) or more
        except Exception:  # one project's folder must not stop the others
            log.exception("Looking for new graphs of project %s failed", project_id)
    return more


class Watcher:
    """The thread that looks every few minutes while LUMINA runs, and every minute while a graph is
    being copied or waits for its turn."""

    TICK_SECONDS = 30.0

    def __init__(self, sessions: sessionmaker[Session], settings: Settings) -> None:
        self.sessions, self.settings = sessions, settings
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._next = 0.0  # time.monotonic()

    def start(self) -> None:
        if self.settings.job_workers <= 0:
            return
        self._thread = threading.Thread(target=self._loop, name="lumina-graphs", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.wait(self.TICK_SECONDS):
            try:
                self.tick(time.monotonic())
            except Exception:
                log.exception("Looking for new graphs failed")

    def tick(self, now: float) -> bool:
        """Look when it is time. True when it did."""
        if now < self._next:
            return False
        with self.sessions() as db:
            if not is_on(db):
                return False
        more = look_everywhere(self.sessions, self.settings)
        self._next = now + (REST_SECONDS if more else LOOK_MINUTES * 60)
        return True

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)


# -- taking ------------------------------------------------------------------------------
def _take_failed(ctx: jobs.JobContext, payload: dict[str, Any], error: str) -> None:
    with ctx.sessions() as db:
        project = db.get(Project, uuid.UUID(payload["project_id"]))
        if project is None:
            return
        # The file is still in its folder, and the next look tries again. When it is in LUMINA's
        # data already, go on from there.
        if not _resume(db, ctx.settings, project):
            inbox_of(db, project).problem = f"The last graph couldn't be taken: {error[:500]}"
        db.commit()


@jobs.handler("graph_take", on_failure=_take_failed)
def take(ctx: jobs.JobContext, payload: dict[str, Any]) -> None:
    """Move the next finished graph out of the project's folder and have it checked."""
    with ctx.sessions() as guard:
        # Held until the file has moved, so a second job can't take this one for a leftover.
        name = f"graph_take {payload['project_id']}"
        if guard.scalar(select(func.pg_try_advisory_xact_lock(func.hashtext(name)))):
            _take(ctx, payload)
    jobs.wake()


def _take(ctx: jobs.JobContext, payload: dict[str, Any]) -> None:
    settings = ctx.settings
    with ctx.sessions() as db:
        project = db.get(Project, uuid.UUID(payload["project_id"]))
        if (
            project is None
            or project.deleted_at is not None
            or project.status != ProjectStatus.active
            or not is_on(db)
        ):
            return
        inbox_of(db, project, lock=True).problem = ""
        if _resume(db, settings, project):
            db.commit()
            return
        # While another graph is checked the file waits: the next look finds it again.
        found = scan(settings, project).next if _checking(db, project) is None else None
        if found is None:
            db.commit()
            return
        info_file = found.path.parent / arrivals.INFO
        read = _stamp(info_file)
        info = arrivals.read_info(found.path.parent)
        version = graphs.create(
            db,
            settings,
            project,
            filename=found.name,
            size=found.size,
            code_date=date.fromisoformat(info.code_date)
            if info.code_date
            else datetime.fromtimestamp(found.changed).date(),
            software_version=info.software_version,
            notes="",
            make_live_if_pass=True,
            actor=arrivals.ACTOR,
            role=arrivals.ROLE,
        )
        db.add(
            GraphArrival(
                project_id=project.id,
                version_id=version.id,
                number=version.number,
                filename=version.filename,
                size=found.size,
                info=info.as_dict(),
            )
        )
        # Written down before the file moves: if LUMINA stops now, _resume sorts it out.
        db.commit()
        _move(found.path, graphs.folder(settings, version) / graphs.PART)
        _taken(db, settings, version)
        db.commit()
        if _stamp(info_file) == read:  # else it belongs to the next graph already
            try:
                info_file.unlink(missing_ok=True)
            except OSError as exc:
                log.warning("%s of %s couldn't be removed: %s", arrivals.INFO, project.key, exc)
        log.info("Graph v%s of %s taken from %s", version.number, project.key, found.path)


def _stamp(path: Path) -> tuple[int, int, int] | None:
    try:
        info = path.lstat()
    except OSError:
        return None
    return info.st_ino, info.st_mtime_ns, info.st_size


def _move(source: Path, target: Path) -> None:
    """Into LUMINA's own data. In one file system the file is only renamed. ``target`` is whole
    or not there: a copy gets that name at the end."""
    try:
        os.replace(source, target)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        copy = target.with_suffix(".copying")
        fd = os.open(source, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as src, copy.open("wb") as dst:
            shutil.copyfileobj(src, dst, 1 << 20)
        os.replace(copy, target)
        source.unlink()
    if not stat.S_ISREG(target.lstat().st_mode):  # swapped for a link since it was found
        target.unlink()
        raise Conflict(f"{source.name} is a link, not a file.")


def _taken(db: Session, settings: Settings, version: GraphVersion) -> None:
    """The file is in LUMINA's data now: have it checked."""
    size = (graphs.folder(settings, version) / graphs.PART).stat().st_size
    version.upload_size = version.received = size
    graphs.complete(db, version)


def _half_taken(db: Session, project: Project) -> GraphVersion | None:
    return db.scalar(
        select(GraphVersion).where(
            GraphVersion.project_id == project.id,
            GraphVersion.status == GraphStatus.receiving,
            GraphVersion.uploaded_role == arrivals.ROLE,
        )
    )


def _resume(db: Session, settings: Settings, project: Project) -> bool:
    """A stop cut this off: go on when the file is here already (True), or start over."""
    version = _half_taken(db, project)
    if version is None:
        return False
    part = graphs.folder(settings, version) / graphs.PART
    if part.is_file() and part.stat().st_size > 0:
        _taken(db, settings, version)
        return True
    came = arrivals.of_version(db, version)
    if came is not None:
        db.delete(came)
        db.flush()
    path = graphs.folder(settings, version)
    db.delete(version)
    db.flush()
    shutil.rmtree(path, ignore_errors=True)
    return False


# -- how it stands -----------------------------------------------------------------------
@dataclass
class Standing:
    """How a project stands, for its graph page and the list in LUMINA Admin.

    ``state``: locked | problem | coming | hold | stopped | waiting | first | hand | quiet | ok
    """

    state: str
    folder: Folder
    inbox: GraphInbox
    live: GraphVersion | None
    version: GraphVersion | None  # the one that waits, was stopped, or is being checked
    stage: str  # while one is coming: wait | take | check
    arrivals: list[GraphArrival]
    problem: str


def _not_live(db: Session, project: Project, live: GraphVersion | None) -> GraphVersion | None:
    """The newest graph that came in by itself and didn't go live. Not one that is older than the
    live one, or, when several can be live, than the one whose place it would take."""
    several = choice.is_on(db)
    found = db.scalars(
        select(GraphVersion)
        .where(
            GraphVersion.project_id == project.id,
            GraphVersion.uploaded_role == arrivals.ROLE,
            GraphVersion.number > (live.number if live and not several else 0),
            GraphVersion.status.in_([GraphStatus.checked, GraphStatus.failed]),
        )
        .order_by(GraphVersion.number.desc())
        .limit(arrivals.MOST_LOOKED_AT if several else 1)
    )
    for version in found:
        now = choice.compared_with(db, version, live) if several else None
        if now is None or now.number < version.number:
            return version
    return None


def standing(
    db: Session,
    settings: Settings,
    project: Project,
    live: GraphVersion | None,
    *,
    shown: int = SHOWN,
) -> Standing:
    inbox = db.get(GraphInbox, project.id) or GraphInbox(
        hold=False, hold_by="", settled_number=0, quiet_days=3, problem=""
    )
    folder = scan(settings, project)
    came = list(
        db.scalars(
            select(GraphArrival)
            .where(GraphArrival.project_id == project.id)
            .order_by(GraphArrival.id.desc())
            .limit(shown)
        )
    )
    version, stage = None, ""
    checking = _checking(db, project)
    if checking is not None and arrivals.by_itself(checking):
        version, stage = checking, "check"
    elif folder.next or _taking(db, project) or _half_taken(db, project):
        stage = "take"
    elif folder.files:
        stage = "wait"
    newest = _not_live(db, project, live)
    problem = folder.problem or inbox.problem
    if project.status != ProjectStatus.active:
        state = "locked"
    elif problem:
        state = "problem"
    elif stage:
        state = "coming"
    elif inbox.hold:
        state, version = "hold", newest
    elif newest is not None and newest.number > inbox.settled_number:
        stopped = newest.result == "fail" or newest.status == GraphStatus.failed
        state, version = "stopped" if stopped else "waiting", newest
    elif not came:
        state = "hand" if live else "first"
    elif came[0].arrived_at < datetime.now(UTC) - timedelta(days=inbox.quiet_days):
        state = "quiet"
    else:
        state = "ok"
    return Standing(state, folder, inbox, live, version, stage, came, problem)


def change(
    db: Session,
    project: Project,
    *,
    actor: str,
    role: str,
    hold: bool | None = None,
    quiet_days: int | None = None,
    settled_number: int | None = None,
) -> None:
    """What the project says about its graphs that come in by themselves."""
    inbox = inbox_of(db, project, lock=True)
    said: list[str] = []
    if quiet_days is not None and quiet_days != inbox.quiet_days:
        if quiet_days not in QUIET_DAYS:
            raise Invalid(f"Pick one of {', '.join(map(str, QUIET_DAYS))} days.")
        inbox.quiet_days = quiet_days
        said.append(f"LUMINA says so when none came for {quiet_days} days")
    if hold is not None and hold != inbox.hold:
        inbox.hold = hold
        inbox.hold_by = actor if hold else ""
        inbox.hold_at = datetime.now(UTC) if hold else None
        said.append(
            "new graphs don't go live by themselves for now"
            if hold
            else "new graphs go live by themselves again"
        )
    if settled_number is not None and settled_number > inbox.settled_number:
        newest = db.scalar(
            select(func.max(GraphVersion.number)).where(GraphVersion.project_id == project.id)
        )
        inbox.settled_number = min(settled_number, newest or 0)
        said.append(f"the live graph stays, v{inbox.settled_number} was read")
    if said:
        audit.record(
            db,
            actor=actor,
            actor_role=role,
            action="graph_updates.changed",
            entity="project",
            entity_id=str(project.id),
            summary=f"New code graphs of {project.key}: {'; '.join(said)}",
        )


def everything(db: Session, settings: Settings) -> list[tuple[Project, Standing]]:
    """Every project, for LUMINA Admin."""
    projects = _projects(db)
    live = graphs.live_by_project(db, [p.id for p in projects])
    return [(p, standing(db, settings, p, live.get(p.id), shown=1)) for p in projects]
