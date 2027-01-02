"""Files stored once by SHA-256 in ``data/files``, and what LUMINA found inside them.

Layout in the central folder::

    data/files/ab/abcdef...            the file itself
    data/files/ab/abcdef....inventory.json   its file list (archives) or first-bytes check
    data/files/ab/abcdef....d/         nested archives unpacked to list them
    data/files/tmp/                    downloads still arriving
"""

import hashlib
import json
import os
import uuid
from contextlib import suppress
from pathlib import Path
from typing import IO, Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lumina import jobs
from lumina.config import Settings
from lumina.files import archives
from lumina.models import InventoryStatus, StoredFile


def files_root(settings: Settings) -> Path:
    return settings.data_dir / "files"


def blob_path(settings: Settings, sha: str) -> Path:
    return files_root(settings) / sha[:2] / sha


def cache_dir(settings: Settings, sha: str) -> Path:
    return blob_path(settings, sha).with_name(sha + ".d")


def inventory_path(settings: Settings, sha: str) -> Path:
    return blob_path(settings, sha).with_name(sha + ".inventory.json")


def limits(settings: Settings) -> archives.Limits:
    return archives.Limits(
        max_depth=settings.archive_max_depth,
        max_entries=settings.archive_max_entries,
        max_inner_bytes=settings.archive_max_inner_bytes,
        max_file_bytes=settings.max_file_bytes,
    )


class HashingWriter:
    """Writes to a temporary file in the central folder and hashes on the way."""

    def __init__(self, settings: Settings) -> None:
        tmp = files_root(settings) / "tmp"
        tmp.mkdir(parents=True, exist_ok=True)
        self.path = tmp / f"{uuid.uuid4().hex}.part"
        self._file: IO[bytes] = open(self.path, "wb")  # noqa: SIM115 - closed in close()
        self._hash = hashlib.sha256()
        self.size = 0

    def write(self, data: bytes) -> int:
        self._file.write(data)
        self._hash.update(data)
        self.size += len(data)
        return len(data)

    def close(self) -> None:
        self._file.close()

    def discard(self) -> None:
        self.close()
        with suppress(FileNotFoundError):
            self.path.unlink()

    @property
    def sha256(self) -> str:
        return self._hash.hexdigest()


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(4 * 1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def hold(db: Session, sha: str) -> StoredFile | None:
    """The stored file, kept from being deleted until the caller's transaction ends
    (services/deletion.py locks the same row). None: it isn't there (any more)."""
    return db.scalar(
        select(StoredFile)
        .where(StoredFile.sha256 == sha)
        .with_for_update(read=True, key_share=True)
        .execution_options(populate_existing=True)
    )


def store(db: Session, settings: Settings, tmp: Path, sha: str, name: str) -> StoredFile:
    """Move a finished temporary file into the store, or drop it if the bytes are known.

    Queues the job that looks inside it. The caller commits.
    """
    dest = blob_path(settings, sha)
    # The same file can come twice at the same moment.
    db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(sha, 0))))
    stored = hold(db, sha)
    if stored is not None and dest.is_file():
        tmp.unlink(missing_ok=True)
        look_again(db, settings, stored, name)
        return stored
    dest.parent.mkdir(parents=True, exist_ok=True)
    os.replace(tmp, dest)
    size = dest.stat().st_size
    if stored is None:
        stored = StoredFile(
            sha256=sha, size=size, rel_path=str(dest.relative_to(settings.data_dir))
        )
        db.add(stored)
    _look_inside(db, stored, name)
    return stored


def _look_inside(db: Session, stored: StoredFile, name: str) -> None:
    stored.inventory_status = InventoryStatus.pending
    stored.inventory_error = ""
    db.flush()
    jobs.enqueue(db, "inventory", {"sha256": stored.sha256, "name": name})


def look_again(db: Session, settings: Settings, stored: StoredFile, name: str) -> bool:
    """Queue another look inside a file that is there, when the last one failed or its list is
    gone. Otherwise a disk that was full once would keep the file out of LUMINA for good."""
    status = stored.inventory_status
    lost = status == InventoryStatus.ready and not inventory_path(settings, stored.sha256).is_file()
    if status != InventoryStatus.failed and not lost:
        return False
    _look_inside(db, stored, name)
    return True


def read_inventory(settings: Settings, sha: str) -> dict[str, Any] | None:
    try:
        return json.loads(inventory_path(settings, sha).read_text())
    except (FileNotFoundError, ValueError):
        return None


def _set_status(ctx: jobs.JobContext, sha: str, **values: Any) -> None:
    with ctx.sessions() as db:
        stored = db.get(StoredFile, sha)
        if stored is not None:
            for key, value in values.items():
                setattr(stored, key, value)
            db.commit()


def _inventory_failed(ctx: jobs.JobContext, payload: dict[str, Any], error: str) -> None:
    _set_status(
        ctx, payload["sha256"], inventory_status=InventoryStatus.failed, inventory_error=error
    )


@jobs.handler("inventory", on_failure=_inventory_failed)
def run_inventory(ctx: jobs.JobContext, payload: dict[str, Any]) -> None:
    sha, name = payload["sha256"], payload.get("name") or payload["sha256"]
    settings = ctx.settings
    _set_status(ctx, sha, inventory_status=InventoryStatus.working)
    found = archives.inventory(
        blob_path(settings, sha), name, cache_dir(settings, sha), limits(settings)
    )
    target = inventory_path(settings, sha)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(found, separators=(",", ":")))
    os.replace(tmp, target)
    _set_status(
        ctx,
        sha,
        kind=found["kind"],
        inventory_status=InventoryStatus.ready,
        inventory_error=found.get("error", ""),
        entry_count=found.get("entry_count", 0),
        unpacked_size=found.get("unpacked_size", 0),
    )
