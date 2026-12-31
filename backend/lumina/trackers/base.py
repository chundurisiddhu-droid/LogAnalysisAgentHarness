"""What every tracker adapter provides (docs/06-ticket-sources.md)."""

import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import IO, Any, Protocol

import httpx

from lumina.meter import TRACKER, meter
from lumina.trackers.comments import Block


class TrackerError(Exception):
    """A problem talking to the tracker, in words a user can act on."""


class TicketNotFound(TrackerError):
    pass


class CommentUnsure(TrackerError):
    """The comment went out, but no clear answer came back: it may be in the ticket or not."""


class LoginRefused(TrackerError):
    """The server doesn't accept the service account, so nothing works until a LUMINA Admin
    changes the login."""


@dataclass
class CommentData:
    id: str
    author: str
    created: datetime | None
    body: str

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "author": self.author,
            "created": self.created.isoformat() if self.created else None,
            "body": self.body,
        }


@dataclass
class AttachmentData:
    id: str
    filename: str
    size: int | None
    mime_type: str = ""
    author: str = ""
    created: datetime | None = None
    content_url: str = ""


@dataclass
class TicketData:
    key: str
    url: str
    summary: str
    description: str
    status: str = ""
    priority: str = ""
    component: str = ""
    reporter: str = ""
    created: datetime | None = None
    comments: list[CommentData] = field(default_factory=list)
    attachments: list[AttachmentData] = field(default_factory=list)


@dataclass
class PostedComment:
    id: str  # empty when the tracker didn't say
    url: str


@dataclass
class ConnectionConfig:
    """A project's tracker settings, with the secret already decrypted."""

    kind: str  # jira | rtc
    mode: str  # live | demo
    id: str = ""  # the connection's, to count how long its server takes
    base_url: str = ""
    auth_type: str = "basic"
    username: str = ""
    secret: str = ""
    api_version: str = ""
    verify_tls: bool = True
    ca_bundle: str = ""
    timeout_seconds: int = 60
    extra: dict[str, Any] = field(default_factory=dict)


# In ``ConnectionConfig.extra``: the field of a ticket that has the software version, when it isn't
# the tracker's own one ("Affects versions" in Jira, "Found In" in RTC).
VERSION_FIELD = "version_field"
VERSION_CHARS = 120
MOST_VERSIONS = 20


def names_of(value: Any) -> list[str]:
    """The names in a field with one or several versions, whatever kind of field it is."""
    found = []
    for item in value if isinstance(value, list) else [value]:
        if isinstance(item, dict):
            item = next((item[k] for k in ("name", "value", "dcterms:title") if item.get(k)), "")
        if isinstance(item, str | int | float) and not isinstance(item, bool):
            found.append(" ".join(str(item).split())[:VERSION_CHARS])
    return list(dict.fromkeys(n for n in found if n))[:MOST_VERSIONS]


Progress = Callable[[int], None]


class TrackerAdapter(Protocol):
    def fetch_ticket(self, key: str) -> TicketData: ...

    def fetch_versions(self, key: str) -> list[str]:
        """The software versions that the ticket is about, as the tracker names them. A request of
        its own, so that a server without this field still gives the ticket."""
        ...

    def download(self, attachment: AttachmentData, out: IO[bytes], progress: Progress) -> int: ...

    def test_connection(self) -> str: ...

    def add_comment(self, key: str, blocks: Sequence[Block]) -> PostedComment:
        """Write a comment to a ticket, once. :class:`CommentUnsure` when nobody can say whether
        it arrived; any other error means that nothing was written."""
        ...

    def comment_check(self, prefixes: list[str]) -> str:
        """What the server says in advance about the right to add comments. Raises when the
        service account doesn't have it."""
        ...

    def add_tag(self, key: str, tag: str) -> bool:
        """Put a tag on a ticket, beside those it has. False when it was there already: then
        nothing was written. After any error it can safely be tried again."""
        ...

    def tag_check(self, prefixes: list[str]) -> str:
        """What the server says in advance about the right to change tickets, which a tag needs.
        Raises when the service account doesn't have it."""
        ...

    def close(self) -> None: ...


KEY_PATTERN = re.compile(r"\b([A-Za-z][A-Za-z0-9_]{0,31}-\d{1,12})\b")
NUMBER_PATTERN = re.compile(r"^\s*#?(\d{1,12})\s*$")


def parse_ref(text: str, prefixes: list[str], numeric: bool = False) -> str:
    """Turn what the user typed (a key or a link) into a ticket key.

    Jira: ``SUZ-4821`` or ``https://jira.example.com/browse/SUZ-4821``. RTC work items
    are numbers: ``48211`` or a link ending in ``id=48211`` or ``/workitems/48211``.
    """
    text = text.strip()
    if not text:
        raise TrackerError("Type a bug ID or paste the ticket's link.")
    if numeric:
        match = NUMBER_PATTERN.match(text) or re.search(
            r"(?:id=|workitems/|WorkItem/|/)(\d{1,12})(?:\D*)$", text
        )
        if not match:
            raise TrackerError(f"{text!r} doesn't look like an RTC work item number.")
        return match.group(1)
    match = KEY_PATTERN.search(text.rsplit("/browse/", 1)[-1]) or KEY_PATTERN.search(text)
    if not match:
        raise TrackerError(f"{text!r} doesn't look like a ticket key such as ABC-123.")
    key = match.group(1).upper()
    prefix = key.rsplit("-", 1)[0]
    if prefixes and prefix not in prefixes:
        allowed = ", ".join(f"{p}-…" for p in prefixes)
        raise TrackerError(f"{key} is not a ticket of this project (expected {allowed}).")
    return key


class _Measured(httpx.Client):
    """Counts how long the server takes for each answer, for the Health page. Of a download only
    until it begins."""

    measured_as = ""

    def send(self, request: httpx.Request, **kwargs: Any) -> httpx.Response:
        started, failed = time.monotonic(), True
        try:
            response = super().send(request, **kwargs)
            failed = response.status_code == 401 or response.status_code >= 500
            return response
        finally:
            meter.add(self.measured_as, (time.monotonic() - started) * 1000, failed)


def http_client(config: ConnectionConfig, transport: httpx.BaseTransport | None) -> httpx.Client:
    verify: bool | str = config.ca_bundle or config.verify_tls
    try:
        client = _Measured(
            base_url=config.base_url.rstrip("/"),
            timeout=httpx.Timeout(config.timeout_seconds, connect=min(config.timeout_seconds, 20)),
            verify=verify,
            follow_redirects=True,
            transport=transport,
            headers={"User-Agent": "LUMINA"},
        )
        client.measured_as = TRACKER + config.id
        return client
    except OSError as exc:  # also ssl.SSLError
        raise TrackerError(
            f"The company CA bundle {config.ca_bundle} can't be used ({exc.strerror or exc}). "
            "Check the path on the server."
        ) from exc


def parse_time(value: Any) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    text = value.strip().replace("Z", "+00:00")
    # Jira writes +0100 without a colon.
    if re.search(r"[+-]\d{4}$", text):
        text = text[:-2] + ":" + text[-2:]
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def stream_to(response: httpx.Response, out: IO[bytes], progress: Progress) -> int:
    total = 0
    last = 0
    for chunk in response.iter_bytes(1024 * 1024):
        out.write(chunk)
        total += len(chunk)
        if total - last >= 8 * 1024 * 1024:
            progress(total)
            last = total
    progress(total)
    return total


def explain_http(exc: Exception, what: str) -> TrackerError:
    if isinstance(exc, httpx.ConnectError):
        return TrackerError(f"Can't reach the tracker for {what} ({exc}).")
    if isinstance(exc, httpx.TimeoutException):
        return TrackerError(f"The tracker didn't answer in time for {what}.")
    return TrackerError(f"Talking to the tracker failed for {what} ({type(exc).__name__}: {exc}).")


def comment_failed(exc: httpx.HTTPError, name: str) -> TrackerError:
    """The request that writes a comment got no answer. Did the tracker see it?"""
    if isinstance(exc, httpx.ConnectError | httpx.ConnectTimeout | httpx.PoolTimeout):
        return explain_http(exc, "the comment")
    if isinstance(exc, httpx.TimeoutException):
        return CommentUnsure(f"{name} didn't answer in time.")
    return CommentUnsure(f"The connection to {name} broke ({type(exc).__name__}).")


def says(name: str, said: str) -> str:
    """What the tracker itself said, as a sentence."""
    return f"{name} says: {said}" + ("" if said.endswith((".", "!", "?", "…")) else ".")


def and_list(names: list[str]) -> str:
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)
