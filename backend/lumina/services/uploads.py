"""Files users upload from their PC. Resumable: the browser sends chunks at an offset and,
after a network error, asks where to continue (docs/06, NF-3).

A zip that was split into parts is one upload: its parts come one after the other, and LUMINA makes
one zip of them at the end (files/split_zip.py)."""

import uuid
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from lumina import jobs, secret_box
from lumina.config import Settings
from lumina.errors import Conflict, Invalid, NotFound
from lumina.files import split_zip
from lumina.models import Project, Upload
from lumina.services import people, stored_files

CHUNK_SIZE = 8 * 1024 * 1024  # what the browser sends per request
LINK_SECONDS = 24 * 3600  # how long the address of one upload works without a sign-in


def part_path(settings: Settings, upload_id: uuid.UUID) -> Path:
    return settings.data_dir / "uploads" / f"{upload_id}.part"


def clean_filename(name: str) -> str:
    base = name.replace("\\", "/").rsplit("/", 1)[-1].strip()
    base = "".join(c for c in base if ord(c) >= 32 and c not in '<>:"|?*')
    if not base or base in (".", ".."):
        raise Invalid("The file needs a name.")
    return base[:200]


def get_upload(db: Session, upload_id: Any) -> Upload:
    upload = db.get(Upload, upload_id)
    if upload is None or upload.status == "removed":
        raise NotFound("Upload not found.")
    people.check_open(db, upload.project_id)
    return upload


def link_key(settings: Settings, upload_id: uuid.UUID) -> str:
    """Proof for one upload, for a program that sends the file with a plain address (the curl
    commands of the MCP server). It fits only that upload, for a day."""
    return secret_box.seal(settings.home, f"upload {upload_id}")


def link_fits(settings: Settings, upload_id: str, key: str | None) -> bool:
    return bool(key) and secret_box.unseal(settings.home, key, LINK_SECONDS) == (
        f"upload {upload_id.lower()}"
    )


def create(
    db: Session,
    settings: Settings,
    project: Project,
    filename: str,
    size: int,
    user: str,
    parts: Sequence[tuple[str, int]] = (),
) -> Upload:
    """``parts``: the names and sizes of the parts of a split zip, in the order in which they
    come."""
    if size < 0:
        raise Invalid("The file size can't be negative.")
    if size > settings.max_upload_bytes:
        gb = settings.max_upload_bytes / 1024**3
        raise Invalid(f"Files up to {gb:.0f} GB can be uploaded.")
    if parts:
        filename = _whole_name([clean_filename(name) for name, _ in parts])
        if sum(n for _, n in parts) != size:
            raise Invalid("The sizes of the parts don't add up to the size of the upload.")
    upload = Upload(
        project_id=project.id,
        filename=clean_filename(filename),
        size=size,
        uploaded_by=user,
        parts=[{"name": clean_filename(name), "size": n} for name, n in parts] or None,
    )
    db.add(upload)
    db.flush()
    path = part_path(settings, upload.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    return upload


def _whole_name(names: list[str]) -> str:
    groups = split_zip.groups(names)
    if len(groups) != 1 or len(groups[0].parts) != len(names):
        raise Invalid("These files are not the parts of one split zip.")
    return groups[0].name


async def append_chunk(
    path: Path, received: int, size: int, offset: int, body: AsyncIterator[bytes]
) -> int:
    """Write a chunk at ``offset`` (which must be where the last one ended); returns the
    new number of bytes received. Shared by ticket uploads and graph uploads."""
    if offset != received:
        raise Conflict(f"Continue at byte {received}, not {offset}.")
    written = 0
    with open(path, "r+b") as f:
        f.seek(offset)
        f.truncate()
        async for chunk in body:
            written += len(chunk)
            if offset + written > size:
                f.truncate(offset)
                raise Invalid("More bytes arrived than the file size given at the start.")
            f.write(chunk)
    return offset + written


async def write_chunk(
    settings: Settings, upload: Upload, offset: int, body: AsyncIterator[bytes]
) -> Upload:
    if upload.status != "receiving":
        raise Conflict("This upload is already complete.")
    path = part_path(settings, upload.id)
    upload.received = await append_chunk(path, upload.received, upload.size, offset, body)
    return upload


def complete(db: Session, upload: Upload) -> Upload:
    if upload.status != "receiving":
        return upload
    if upload.received != upload.size:
        raise Conflict(f"Only {upload.received} of {upload.size} bytes have arrived.")
    upload.status = "processing"
    jobs.enqueue(db, "finish_upload", {"upload_id": str(upload.id)})
    return upload


def remove(db: Session, settings: Settings, upload: Upload) -> None:
    """Take an upload out of the picker. Stored bytes stay if an investigation uses them."""
    # Its bytes may be on their way into the store now.
    db.refresh(upload, with_for_update={"of": Upload})
    if upload.status in ("receiving", "processing"):
        part_path(settings, upload.id).unlink(missing_ok=True)
    upload.status = "removed"


def _finish_failed(ctx: jobs.JobContext, payload: dict[str, Any], error: str) -> None:
    with ctx.sessions() as db:
        upload = db.get(Upload, payload["upload_id"], with_for_update={"of": Upload})
        if upload is not None and upload.status == "processing":
            upload.status = "failed"
            if upload.parts:
                upload.error = error
            db.commit()


@jobs.handler("finish_upload", on_failure=_finish_failed)
def run_finish_upload(ctx: jobs.JobContext, payload: dict[str, Any]) -> None:
    settings = ctx.settings
    with ctx.sessions() as db:
        upload = db.get(Upload, payload["upload_id"])
        if upload is None or upload.status != "processing":
            return
        db.commit()  # gigabytes take minutes to read, and there are only a few connections
        part = path = part_path(settings, upload.id)
        if upload.parts:
            whole = _join(settings, upload, part)
            path, sha = whole.path, whole.sha256
        else:
            sha = stored_files.sha256_of(part)
        db.refresh(upload, with_for_update={"of": Upload})
        if upload.status != "processing":  # taken out of the picker in the meantime
            path.unlink(missing_ok=True)
            return
        stored = stored_files.store(db, settings, path, sha, upload.filename)
        upload.sha256 = stored.sha256
        upload.status = "ready"
        upload.completed_at = datetime.now(UTC)
        db.commit()
        part.unlink(missing_ok=True)
    jobs.wake()


def _join(settings: Settings, upload: Upload, path: Path) -> stored_files.HashingWriter:
    pieces, start = [], 0
    for part in upload.parts or []:
        pieces.append(split_zip.Piece(part["name"], path, part["size"], start))
        start += part["size"]
    out = stored_files.HashingWriter(settings)
    try:
        split_zip.join(upload.filename, pieces, out)
        out.close()
    except split_zip.SplitError as exc:
        out.discard()
        path.unlink(missing_ok=True)  # it will never be a zip
        if isinstance(exc, split_zip.PartMissing):
            raise split_zip.SplitError(f"{exc} Add all parts at once.") from exc
        raise
    except BaseException:
        out.discard()
        raise
    return out
