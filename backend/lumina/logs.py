"""LUMINA's own log: ``logs/lumina.log`` in the central folder, and the same lines on
stderr (systemd's journal).

Every line starts with the time (with its UTC offset), the level and the logger, then the
ids of what LUMINA was doing: the request, the job, or the investigation and its turn. The
investigation id is the one in the page's address, so searching the file for it finds
everything about that investigation::

    2026-12-22 08:12:56.157+05:30 ERROR   lumina.harness [investigation=0595df1f-… turn=1
    turn_id=2] Turn 1 failed

(one line in the file). Only LUMINA's own loggers follow ``LUMINA_LOG_LEVEL``; libraries
log warnings and errors, so prompts and log lines that a library would print at DEBUG never
get here. Error texts can still quote a ticket or a log: treat the file like the data.
"""

import logging
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any
from urllib.parse import quote

from starlette.datastructures import MutableHeaders

from lumina.config import Settings
from lumina.meter import MCP, WEB, meter

log = logging.getLogger("lumina.logs")
http_log = logging.getLogger("lumina.http")

FILE_NAME = "lumina.log"
REQUEST_HEADER = "X-Request-Id"
REPEAT_SECONDS = 60

# Copied into the threads that run routes and the agent's tools, like every context variable.
_ids: ContextVar[dict[str, str] | None] = ContextVar("lumina_log_ids", default=None)
_handlers: list[logging.Handler] = []


@contextmanager
def bind(**ids: Any) -> Iterator[None]:
    """Put these ids on every line logged inside the block (empty ones are left out)."""
    added = {k: str(v) for k, v in ids.items() if v not in (None, "")}
    token = _ids.set({**(_ids.get() or {}), **added})
    try:
        yield
    finally:
        _ids.reset(token)


def current(name: str) -> str:
    return (_ids.get() or {}).get(name, "")


class LineFormatter(logging.Formatter):
    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)-7s %(part)s%(ids)s %(message)s")

    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:  # noqa: N802
        at = datetime.fromtimestamp(record.created).astimezone()
        return at.isoformat(sep=" ", timespec="milliseconds")

    def format(self, record: logging.LogRecord) -> str:
        # uvicorn logs its normal messages under this name too.
        record.part = "uvicorn" if record.name == "uvicorn.error" else record.name
        ids = _ids.get() or {}
        record.ids = f" [{' '.join(f'{k}={v}' for k, v in ids.items())}]" if ids else ""
        repeats = getattr(record, "repeats", 0)
        if repeats:
            record.ids += f" ({repeats} more like this since the last one shown)"
        # Tracebacks, and texts from outside with line breaks in them, are indented: only a
        # real entry starts at the beginning of a line.
        return "\n    ".join(super().format(record).splitlines())


class Repeats(logging.Filter):
    """The same traceback again within a minute is counted, not written. While the database
    is down every worker fails every two seconds, which would soon push everything else out
    of the rotating files. A different message or other ids are never held back."""

    def __init__(self) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._seen: dict[tuple[Any, ...], tuple[float, int]] = {}

    def filter(self, record: logging.LogRecord) -> bool:
        record.repeats = 0
        if not record.exc_info:
            return True
        ids = tuple((_ids.get() or {}).items())
        key = (record.name, record.getMessage(), record.exc_info[0], ids)
        with self._lock:
            shown, held = self._seen.get(key, (0.0, 0))
            if record.created - shown < REPEAT_SECONDS:
                self._seen[key] = (shown, held + 1)
                return False
            record.repeats = held
            if len(self._seen) > 500:
                oldest = record.created - REPEAT_SECONDS
                self._seen = {k: v for k, v in self._seen.items() if v[0] > oldest}
            self._seen[key] = (record.created, 0)
        return True


def file_path(settings: Settings) -> Path:
    return settings.logs_dir / FILE_NAME


def setup(settings: Settings) -> Path | None:
    """Send all logging to the log file and stderr (``lumina serve`` calls this once,
    before the web server starts). Returns the file, or None if it can't be written: then
    LUMINA still runs and logs to stderr only."""
    close()
    root = logging.getLogger()
    root.setLevel(logging.WARNING)
    logging.getLogger("lumina").setLevel(settings.log_level)
    logging.getLogger("uvicorn").setLevel(logging.INFO)  # started, stopped, crashed requests
    for client in ("openai", "anthropic"):  # retries of a model call
        logging.getLogger(client).setLevel(logging.INFO)
    _add(root, logging.StreamHandler())
    path = file_path(settings)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            path,
            maxBytes=settings.log_file_mb * 1024**2,
            backupCount=settings.log_files_kept,
            encoding="utf-8",
            errors="backslashreplace",
        )
    except OSError as exc:
        log.warning("The log file can't be written, so LUMINA logs to stderr only: %s", exc)
        return None
    _add(root, handler)
    return path


def _add(root: logging.Logger, handler: logging.Handler) -> None:
    handler.setFormatter(LineFormatter())
    handler.addFilter(Repeats())
    root.addHandler(handler)
    _handlers.append(handler)


def close() -> None:
    """Take LUMINA's handlers off again (a second setup, tests)."""
    while _handlers:
        handler = _handlers.pop()
        logging.getLogger().removeHandler(handler)
        handler.close()


# Seconds that a request waited on purpose, because the client asked for news and there was none.
_waited: ContextVar[list[float] | None] = ContextVar("lumina_waited", default=None)
# How long these take says something about the line and the size of the file, not about LUMINA.
NOT_MEASURED = ("/health", "/health/check", "/content", "/stream")


def waited(seconds: float) -> None:
    """The request that this belongs to waited on purpose: that doesn't count as slow."""
    so_far = _waited.get()
    if so_far is not None:
        so_far[0] += seconds


def _measure(path: str, status: int, seconds: float) -> None:
    """Count how long LUMINA needed until its answer began, for the Health page."""
    kind = MCP if path.startswith("/mcp") else WEB if path.startswith("/api/") else ""
    if kind and not path.endswith(NOT_MEASURED) and "/uploads/" not in path:
        meter.add(kind, max(0.0, seconds) * 1000, failed=status >= 500)


class RequestLog:
    """ASGI middleware: gives every request an id (also in the ``X-Request-Id`` header of
    the answer), logs one line when it ends, and counts how long it took. The query is left out:
    it can hold what someone searched for."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = uuid.uuid4().hex[:12]
        # Not reset at the end: the web server logs a crashed request after this returns, in
        # the same task, and that line needs the id too. Every request is its own task.
        _ids.set({"request": request_id})
        on_purpose = [0.0]
        _waited.set(on_purpose)
        started = time.monotonic()
        answered = 0.0
        status = 500  # an exception before the answer started

        async def send_with_id(message: Any) -> None:
            nonlocal status, answered
            if message["type"] == "http.response.start":
                status, answered = message["status"], time.monotonic()
                MutableHeaders(scope=message)[REQUEST_HEADER] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            path = scope["path"]
            _measure(path, status, (answered or time.monotonic()) - started - on_purpose[0])
            if status >= 500:
                level = logging.WARNING
            elif path.startswith(("/api/", "/mcp")) and not path.endswith("/health"):
                level = logging.INFO
            else:
                level = logging.DEBUG  # the web app's own files, health checks
            client = scope.get("client")
            http_log.log(
                level,
                "%s %s %s in %d ms, from %s",
                scope["method"],
                quote(path),
                status,
                (time.monotonic() - started) * 1000,
                client[0] if client else "?",
            )
