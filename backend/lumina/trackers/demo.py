"""A demo tracker: made-up tickets with generated logs, for trying LUMINA without Jira or RTC.

Choose "Demo" as the tracker mode of a project in LUMINA Admin. Every key of the
project (``ABC-123``, or a number for RTC projects) gives the same made-up ticket each
time, with a log file, a bugreport zip that holds a nested tar.gz, a CAN trace, a binary
dump, an image and a PDF. In tickets whose number ends with 9, one zip is split into parts. Key
number 0 is "not found". Nothing here is real data.
"""

import hashlib
import io
import random
import tarfile
import zipfile
import zlib
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import IO

from lumina.trackers.base import (
    AttachmentData,
    CommentData,
    ConnectionConfig,
    PostedComment,
    Progress,
    TicketData,
    TicketNotFound,
)
from lumina.trackers.comments import Block

TOPICS = [
    (
        "Telematics upload stops after ignition cycle",
        "After an ignition off/on cycle the telematics unit no longer uploads trip data. "
        "The vehicle slept for about an hour before the cycle. Uploads did not resume until "
        "the next full reboot. Seen twice on bench 3.",
        "Uplink",
    ),
    (
        "Head unit restarts when a USB stick is inserted",
        "Inserting a USB stick with many folders makes the head unit restart after about "
        "20 seconds. The media scanner log stops shortly before the restart.",
        "Media",
    ),
    (
        "Cluster clock drifts after deep sleep",
        "After a night in deep sleep the cluster clock is two to three minutes behind the "
        "head unit. Time sync messages are seen on the bus, but the clock is not corrected.",
        "TimeSync",
    ),
    (
        "Rear camera image freezes when reversing at night",
        "With low light the rear camera image freezes for a few seconds after selecting "
        "reverse. It recovers by itself. Happens about one time in five.",
        "Camera",
    ),
]
PEOPLE = ["Bench tester", "Integrator", "Developer", "Test lead", "System engineer"]
COMMENTS = [
    "Other vehicles uploaded fine in the same window, so the backend looks OK.",
    "Reproduced twice, both times after the vehicle slept for more than 45 minutes.",
    "Attached the full bugreport from the second reproduction.",
    "The scheduler log shows the job was queued but never started.",
    "Could this be related to the power mode change last sprint?",
    "Same build on bench 2 does not show it, but bench 2 never sleeps that long.",
    "Raised priority, this blocks the release candidate.",
]
TAGS = ["Uplink", "Scheduler", "PowerMgr", "ConnMgr", "Modem", "TokenSvc", "CanIf"]


def _rng(key: str, salt: str = "") -> random.Random:
    return random.Random(int(hashlib.sha256(f"{key}:{salt}".encode()).hexdigest()[:16], 16))


def _logcat(key: str, name: str, lines: int, start: datetime) -> bytes:
    rng = _rng(key, name)
    out = io.StringIO()
    t = start
    for i in range(lines):
        t += timedelta(milliseconds=rng.randint(1, 400))
        level = rng.choices("VDIWE", weights=[2, 6, 10, 2, 1])[0]
        tag = rng.choice(TAGS)
        pid, tid = 1200 + rng.randint(0, 40), 1300 + rng.randint(0, 200)
        if i == lines // 2:
            msg, level, tag = "ignition OFF -> sleep requested", "I", "PowerMgr"
        elif i == lines // 2 + 40:
            msg, level, tag = "wake-up reason CAN, ignition ON", "I", "PowerMgr"
        elif i > lines // 2 + 40 and tag == "Uplink" and rng.random() < 0.3:
            msg, level = "upload skipped: token not refreshed", "W"
        else:
            msg = rng.choice(
                [
                    "tick",
                    f"queue depth {rng.randint(0, 9)}",
                    f"state {rng.randint(0, 5)} -> {rng.randint(0, 5)}",
                    "heartbeat ok",
                    f"retry in {rng.randint(100, 5000)} ms",
                ]
            )
        stamp = t.strftime("%m-%d %H:%M:%S.") + f"{t.microsecond // 1000:03d}"
        out.write(f"{stamp} {pid:5d} {tid:5d} {level} {tag}: {msg}\n")
    return out.getvalue().encode()


def _dmesg(key: str) -> bytes:
    rng = _rng(key, "dmesg")
    t = 0.0
    lines = []
    for _ in range(300):
        t += rng.random() * 0.5
        lines.append(f"[{t:12.6f}] {rng.choice(['usb 1-1', 'mmc0', 'can0', 'wlan0'])}: event")
    return ("\n".join(lines) + "\n").encode()


def _can_trace(key: str, start: datetime) -> bytes:
    rng = _rng(key, "can")
    ts = start.timestamp()
    lines = []
    for _ in range(4000):
        ts += rng.random() * 0.01
        frame = rng.choice(["1A3", "2F0", "3C1", "0F4"])
        data = "".join(f"{rng.randint(0, 255):02X}" for _ in range(8))
        lines.append(f"({ts:.6f}) can0 {frame}#{data}")
    return ("\n".join(lines) + "\n").encode()


def _png() -> bytes:
    raw = b"".join(b"\x00" + b"\xd1\x00\x1f" * 8 for _ in range(8))

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        crc = zlib.crc32(body).to_bytes(4, "big")
        return len(data).to_bytes(4, "big") + body + crc

    header = (8).to_bytes(4, "big") * 2 + b"\x08\x02\x00\x00\x00"
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def _pdf() -> bytes:
    return (
        b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        b"2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"
    )


def _tar_gz(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _split(name: str, data: bytes) -> list[tuple[str, bytes]]:
    """A zip in five parts: name.001 to name.004, and name.zip at the end."""
    size = len(data) // 5 + 1
    parts = [data[i : i + size] for i in range(0, len(data), size)]
    stem = name.removesuffix(".zip")
    numbered = [(f"{stem}.{i:03d}", part) for i, part in enumerate(parts[:-1], start=1)]
    return [*numbered, (name, parts[-1])]


@lru_cache(maxsize=16)
def _attachments(key: str) -> tuple[tuple[str, bytes], ...]:
    rng = _rng(key, "files")
    start = datetime(2026, 12, 10, 8, 0, tzinfo=UTC) + timedelta(minutes=rng.randint(0, 600))
    day = start.strftime("%Y-%m-%d")
    tomb = b"*** *** *** *** *** *** *** *** *** *** *** *** *** *** *** ***\n"
    bugreport: dict[str, bytes] = {
        "bugreport.txt": b"== dumpstate: " + day.encode() + b"\nBuild: demo-24.50.1\n",
        "logcat/logcat_main.txt": _logcat(key, "main", 6000, start),
        "logcat/logcat_radio.txt": _logcat(key, "radio", 2000, start),
        "logcat/logcat_events.txt": _logcat(key, "events", 1500, start),
        "dmesg.txt": _dmesg(key),
        "tombstones.tar.gz": _tar_gz(
            {
                "tombstone_00": tomb + b"pid: 1234, tid: 1250, name: uplinkd\nsignal 6\n",
                "tombstone_01": tomb + b"pid: 1301, tid: 1302, name: schedd\nsignal 11\n",
            }
        ),
        "screenshots/screen_01.png": _png(),
        "screenshots/screen_02.png": _png(),
    }
    for i in range(24):
        bugreport[f"FS/data/system/file_{i:02d}.xml"] = f"<x n='{i}'/>\n".encode() * 20
    bugreport["FS/system/lib/libdemo.so"] = bytes(rng.randrange(256) for _ in range(20000))
    uplink = {
        "http.log": _logcat(key, "http", 1500, start),
        "scheduler.log": _logcat(key, "sched", 1200, start),
    }
    for i in range(6):
        uplink[f"worker_{i}.log"] = _logcat(key, f"worker{i}", 300, start)
    uplink_zip = [("uplink_debug.zip", _zip(uplink))]
    if key.endswith("9"):
        uplink_zip = _split(*uplink_zip[0])
    return (
        (f"main_{day}.log", _logcat(key, "top", 3000, start)),
        (f"bugreport_{day}.zip", _zip(bugreport)),
        *uplink_zip,
        ("can_trace.txt", _can_trace(key, start)),
        ("diag_dump.bin", bytes(rng.randrange(256) for _ in range(150_000))),
        ("screenshot_dashboard.png", _png()),
        ("test_report.pdf", _pdf()),
    )


MIME = {
    ".log": "text/plain",
    ".txt": "text/plain",
    ".zip": "application/zip",
    ".bin": "application/octet-stream",
    ".png": "image/png",
    ".pdf": "application/pdf",
}


class DemoAdapter:
    def __init__(self, config: ConnectionConfig) -> None:
        self.config = config

    def close(self) -> None:
        pass

    def fetch_ticket(self, key: str) -> TicketData:
        if key.rsplit("-", 1)[-1].lstrip("0") == "":
            raise TicketNotFound(f"{key} doesn't exist in the demo tracker.")
        rng = _rng(key)
        summary, description, component = TOPICS[rng.randrange(len(TOPICS))]
        created = datetime(2026, 12, 10, 9, 0, tzinfo=UTC) - timedelta(days=rng.randint(0, 20))
        comments = [
            CommentData(
                id=str(1000 + i),
                author=PEOPLE[(i + rng.randrange(5)) % len(PEOPLE)],
                created=created + timedelta(hours=6 * (i + 1)),
                body=text,
            )
            for i, text in enumerate(COMMENTS)
        ]
        attachments = [
            AttachmentData(
                id=f"demo-{i + 1}",
                filename=name,
                size=len(data),
                mime_type=MIME.get(name[name.rfind(".") :], "application/octet-stream"),
                author=PEOPLE[0],
                created=created + timedelta(hours=2),
                content_url=key,
            )
            for i, (name, data) in enumerate(_attachments(key))
        ]
        return TicketData(
            key=key,
            url=f"demo://{key}",
            summary=summary,
            description=description,
            status="Open",
            priority=rng.choice(["High", "Medium", "Highest"]),
            component=component,
            reporter=PEOPLE[1],
            created=created,
            comments=comments,
            attachments=attachments,
        )

    def fetch_versions(self, key: str) -> list[str]:
        """Made up, like the rest. One in four names none."""
        return _rng(key, "version").choice([["1.2.3"], ["1.2.2"], ["1.2.1"], []])

    def download(self, attachment: AttachmentData, out: IO[bytes], progress: Progress) -> int:
        index = int(attachment.id.removeprefix("demo-")) - 1
        key = attachment.content_url
        data = _attachments(key)[index][1]
        out.write(data)
        progress(len(data))
        return len(data)

    def test_connection(self) -> str:
        return "Demo tracker: made-up tickets, no server needed."

    def add_comment(self, key: str, blocks: Sequence[Block]) -> PostedComment:
        return PostedComment("", f"demo://{key}")  # goes nowhere: a demo ticket never changes

    def comment_check(self, prefixes: list[str]) -> str:
        return "A comment to a demo ticket goes nowhere."

    def add_tag(self, key: str, tag: str) -> bool:
        return True  # goes nowhere, too

    def tag_check(self, prefixes: list[str]) -> str:
        return "A tag for a demo ticket goes nowhere."
