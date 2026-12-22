"""Which release is running on the central data, and keeping it to one release at a time.

Every LUMINA process writes a heartbeat row every few seconds. A process refuses to start
while a process of a different release has sent a heartbeat recently: two releases writing
the same database and folders at once could corrupt data. Processes of the same release
(the API and, later, workers) run side by side.
"""

import logging
import os
import socket
import threading
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, inspect, select, update
from sqlalchemy.orm import Session, sessionmaker

from lumina import __version__, audit, db
from lumina.config import PACKAGE_DIR, Settings
from lumina.models import Release, ReleaseHeartbeat

log = logging.getLogger("lumina.releases")


class OtherReleaseRunning(RuntimeError):
    pass


def release_dir() -> str:
    """Where this release's code is installed (inside its release folder's venv)."""
    return str(PACKAGE_DIR)


def check_single_release(db: Session, *, stale_after: timedelta) -> None:
    cutoff = datetime.now(UTC) - stale_after
    others = list(
        db.scalars(
            select(ReleaseHeartbeat).where(
                ReleaseHeartbeat.version != __version__, ReleaseHeartbeat.last_seen > cutoff
            )
        )
    )
    if others:
        o = others[0]
        raise OtherReleaseRunning(
            f"LUMINA {o.version} is still running on this data (host {o.host}, process "
            f"{o.pid}, last seen {o.last_seen:%H:%M:%S} UTC). Stop it first, for example with "
            "`systemctl stop lumina`, then start this release. A crashed process stops "
            f"counting after {int(stale_after.total_seconds())} seconds."
        )


def guard(settings: Settings) -> None:
    """Refuse to go on while another release runs on this data (start, migrate, ...)."""
    if not settings.single_release_check:
        return
    if not inspect(db.get_engine()).has_table("release_heartbeats"):
        return  # a database from before release heartbeats existed
    with db.get_sessionmaker()() as session:
        check_single_release(session, stale_after=timedelta(seconds=settings.heartbeat_seconds * 3))


def record_start(db: Session, schema_revision: str) -> None:
    """Keep the release history, and note a switch between releases in the audit log."""
    host = socket.gethostname()
    previous = db.scalar(select(Release).order_by(Release.last_started_at.desc()).limit(1))
    now = datetime.now(UTC)
    row = db.get(Release, __version__)
    if row is None:
        db.add(Release(version=__version__, schema_revision=schema_revision, last_host=host))
    else:
        row.schema_revision = schema_revision
        row.last_started_at = now
        row.last_host = host
    if previous is None or previous.version != __version__:
        before = {"version": previous.version} if previous else None
        audit.record(
            db,
            actor="LUMINA",
            actor_role="system",
            action="release.switch",
            entity="release",
            entity_id=__version__,
            summary=(
                f"Release {__version__} started on this data"
                + (f" (was {previous.version})" if previous else " for the first time")
            ),
            before=before,
            after={"version": __version__, "schema_revision": schema_revision, "host": host},
        )
    db.commit()


class Heartbeat:
    """Background thread that keeps this process's heartbeat row fresh."""

    def __init__(self, sessions: sessionmaker[Session], every_seconds: int) -> None:
        self.sessions = sessions
        self.every = every_seconds
        self.id = uuid.uuid4()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="lumina-heartbeat", daemon=True)

    def start(self) -> None:
        with self.sessions() as db:
            db.add(
                ReleaseHeartbeat(
                    id=self.id,
                    version=__version__,
                    host=socket.gethostname(),
                    pid=os.getpid(),
                    release_dir=release_dir(),
                )
            )
            db.commit()
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.wait(self.every):
            try:
                with self.sessions() as db:
                    db.execute(
                        update(ReleaseHeartbeat)
                        .where(ReleaseHeartbeat.id == self.id)
                        .values(last_seen=datetime.now(UTC))
                    )
                    db.commit()
            except Exception:  # a database hiccup must not kill the thread
                log.exception("Heartbeat update failed")

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=5)
        try:
            with self.sessions() as db:
                db.execute(delete(ReleaseHeartbeat).where(ReleaseHeartbeat.id == self.id))
                db.commit()
        except Exception:
            log.exception("Couldn't remove the heartbeat row")
