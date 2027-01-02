"""Background jobs in PostgreSQL (no Redis): downloads, looking inside archives, inputs.

A route adds a job with :func:`enqueue` and commits; worker threads in the LUMINA
process pick jobs with ``FOR UPDATE SKIP LOCKED``. Jobs survive a restart or an upgrade:
when LUMINA starts, jobs that were running in a process that has gone are queued again
(at most :data:`MAX_ATTEMPTS` times).
"""

import logging
import os
import socket
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from lumina import logs
from lumina.config import Settings
from lumina.models import Job, JobStatus

log = logging.getLogger("lumina.jobs")

MAX_ATTEMPTS = 3
POLL_SECONDS = 2.0


@dataclass
class JobContext:
    settings: Settings
    sessions: sessionmaker[Session]
    job_id: int


Handler = Callable[[JobContext, dict[str, Any]], None]
FailureHook = Callable[[JobContext, dict[str, Any], str], None]

_handlers: dict[str, tuple[Handler, FailureHook | None]] = {}
_wake = threading.Event()


def handler(kind: str, on_failure: FailureHook | None = None) -> Callable[[Handler], Handler]:
    """Register the function that runs jobs of this kind."""

    def register(fn: Handler) -> Handler:
        _handlers[kind] = (fn, on_failure)
        return fn

    return register


def worker_name() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def enqueue(db: Session, kind: str, payload: dict[str, Any]) -> Job:
    """Add a job. It runs once the caller commits."""
    job = Job(kind=kind, payload=payload)
    db.add(job)
    return job


def wake() -> None:
    """Tell idle workers there is new work (call after the commit)."""
    _wake.set()


def _claim(
    db: Session, worker: str, only: Sequence[str] = (), without: Sequence[str] = ()
) -> Job | None:
    query = select(Job).where(Job.status == JobStatus.queued)
    if only:
        query = query.where(Job.kind.in_(only))
    if without:
        query = query.where(Job.kind.not_in(without))
    job = db.scalar(query.order_by(Job.id).limit(1).with_for_update(skip_locked=True))
    if job is None:
        db.rollback()
        return None
    job.status = JobStatus.running
    job.attempts += 1
    job.worker = worker
    job.started_at = datetime.now(UTC)
    db.commit()
    return job


def _finish(sessions: sessionmaker[Session], job_id: int, error: str = "") -> None:
    with sessions() as db:
        db.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(
                status=JobStatus.failed if error else JobStatus.done,
                error=error,
                finished_at=datetime.now(UTC),
            )
        )
        db.commit()


def run_one(
    sessions: sessionmaker[Session],
    settings: Settings,
    worker: str = "",
    only: Sequence[str] = (),
    without: Sequence[str] = (),
) -> bool:
    """Run the oldest queued job (only of these kinds, or of any other one). Returns False when
    there was none."""
    with sessions() as db:
        job = _claim(db, worker or worker_name(), only, without)
        if job is None:
            return False
        job_id, kind, payload = job.id, job.kind, dict(job.payload or {})
    ctx = JobContext(settings=settings, sessions=sessions, job_id=job_id)
    fn, _ = _handlers.get(kind, (None, None))
    if fn is None:
        _finish(sessions, job_id, f"No handler for job kind {kind!r}")
        return True
    with logs.bind(investigation=payload.get("investigation_id"), job=job_id):
        started = time.monotonic()
        try:
            fn(ctx, payload)
        except Exception as exc:
            message = str(exc) or type(exc).__name__
            log.warning("Job %s (%s) failed: %s", job_id, kind, message, exc_info=True)
            _tell_failed(ctx, kind, payload, message)
            _finish(sessions, job_id, message)
            return True
        _finish(sessions, job_id)
        log.info("Job %s (%s) done in %.1f s", job_id, kind, time.monotonic() - started)
        return True


def _tell_failed(ctx: JobContext, kind: str, payload: dict[str, Any], message: str) -> None:
    """So that a person sees it, and nothing waits for this job any more."""
    _, on_failure = _handlers.get(kind, (None, None))
    if on_failure is not None:
        try:
            on_failure(ctx, payload, message)
        except Exception:
            log.exception("Failure hook of job %s failed", ctx.job_id)


def run_all(sessions: sessionmaker[Session], settings: Settings, limit: int = 1000) -> int:
    """Run jobs until none is left (tests, and `lumina` commands). Returns how many ran."""
    count = 0
    while count < limit and run_one(sessions, settings):
        count += 1
    return count


def recover(sessions: sessionmaker[Session], settings: Settings) -> int:
    """Queue again the jobs that were running when LUMINA stopped. At start-up, before any worker
    runs: a name can't tell whose job it was, because in a container each process has the same."""
    given_up = []
    with sessions() as db:
        stuck = db.scalars(select(Job).where(Job.status == JobStatus.running)).all()
        for job in stuck:
            if job.attempts >= MAX_ATTEMPTS:
                job.status = JobStatus.failed
                job.error = f"LUMINA stopped while this job ran, {job.attempts} times. Not retried."
                job.finished_at = datetime.now(UTC)
                given_up.append((job.id, job.kind, dict(job.payload or {}), job.error))
            else:
                job.status = JobStatus.queued
                job.worker = ""
        db.commit()
    for job_id, kind, payload, error in given_up:
        ctx = JobContext(settings=settings, sessions=sessions, job_id=job_id)
        with logs.bind(investigation=payload.get("investigation_id"), job=job_id):
            log.warning("Job %s (%s) is given up: %s", job_id, kind, error)
            _tell_failed(ctx, kind, payload, error)
    return len(stuck)


class Workers:
    """A few threads that run jobs while the LUMINA process runs: only some kinds of them, or all
    the others, so that jobs of many minutes don't keep the others waiting."""

    def __init__(
        self,
        sessions: sessionmaker[Session],
        settings: Settings,
        count: int,
        only: Sequence[str] = (),
        without: Sequence[str] = (),
    ) -> None:
        self.sessions, self.settings, self.count = sessions, settings, count
        self.only, self.without = only, without
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        for i in range(self.count):
            thread = threading.Thread(
                target=self._loop,
                name=f"lumina-{self.only[0] if self.only else 'job'}-{i}",
                daemon=True,
            )
            thread.start()
            self._threads.append(thread)

    def _loop(self) -> None:
        worker = worker_name()
        while not self._stop.is_set():
            try:
                ran = run_one(self.sessions, self.settings, worker, self.only, self.without)
            except Exception:
                log.exception("Job worker error")
                ran = False
            if not ran:
                _wake.wait(POLL_SECONDS)
                _wake.clear()

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        _wake.set()
        for thread in self._threads:
            thread.join(timeout)
