"""The documents of a project that the skill builder reads (docs/20): adding, reading, removing.

A document is read in a process of its own (documents/reader.py). A page from a scanner has no
text, only a picture: the project's model reads it. Everything of a document is in one folder,
``data/documents/<id>/``: the file as it was added, ``text.json`` with its chapters, and its
pictures.
"""

import json
import logging
import re
import shutil
import uuid
from collections.abc import AsyncIterator, Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lumina import audit
from lumina.config import Settings
from lumina.documents import pdf, reader
from lumina.documents.chapters import CantRead, Document
from lumina.documents.library import Library, Text
from lumina.errors import Forbidden, Invalid, NotFound
from lumina.harness import skill_builder
from lumina.models import DocumentStatus, Project, ProjectDocument
from lumina.services import people
from lumina.services.people import Caller
from lumina.services.uploads import clean_filename

log = logging.getLogger("lumina.skills")

MAX_BYTES = 300 * 1024**2
AT_ONCE = 4  # pages that the model reads at the same time
BATCH = 8  # pages that are drawn at the same time
SCANNED = (
    "This PDF has only pictures of pages, most likely from a scanner, and the model {model} "
    "doesn't take pictures. Add the Word file that it was made from, or a PDF saved from Word."
)

Progress = Callable[[str, str], None]


def folder(settings: Settings, doc: ProjectDocument) -> Path:
    return settings.data_dir / "documents" / str(doc.id)


def _original(settings: Settings, doc: ProjectDocument) -> Path:
    return folder(settings, doc) / f"original{Path(doc.filename).suffix.lower()}"


def of_project(db: Session, project_id: uuid.UUID) -> list[ProjectDocument]:
    d = ProjectDocument
    return list(
        db.scalars(
            select(d).where(d.project_id == project_id, d.removed_at.is_(None)).order_by(d.number)
        )
    )


def get(db: Session, project: Project, document_id: uuid.UUID) -> ProjectDocument:
    doc = db.get(ProjectDocument, document_id)
    if doc is None or doc.project_id != project.id or doc.removed_at is not None:
        raise NotFound("That document isn't there any more.")
    return doc


# -- adding --------------------------------------------------------------------------------
def check_name(filename: str) -> tuple[str, str]:
    """(name, kind), or what to do when LUMINA can't read such a file."""
    name = clean_filename(filename)
    try:
        return name, reader.kind_of(name)
    except CantRead as exc:
        raise Invalid(str(exc)) from exc


async def receive(settings: Settings, body: AsyncIterator[bytes]) -> tuple[Path, int]:
    """The bytes of a file, in a temporary one."""
    path = settings.data_dir / "documents" / f"{uuid.uuid4()}.part"
    path.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    try:
        with open(path, "wb") as f:
            async for chunk in body:
                size += len(chunk)
                if size > MAX_BYTES:
                    raise Invalid(f"A document can have at most {MAX_BYTES // 1024**2} MB.")
                f.write(chunk)
        if not size:
            raise Invalid("The file is empty.")
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path, size


def add(
    db: Session, settings: Settings, project: Project, who: Caller, filename: str, part: Path
) -> ProjectDocument:
    """Keep a received file. :func:`read` makes text of it. The caller holds the project's row, so
    that two files don't get the same number."""
    name, kind = check_name(filename)
    d = ProjectDocument
    number = (db.scalar(select(func.max(d.number)).where(d.project_id == project.id)) or 0) + 1
    others = {x.label for x in of_project(db, project.id)}
    doc = ProjectDocument(
        project_id=project.id,
        number=number,
        label=_label(name, kind, others),
        filename=name,
        kind=kind,
        size=part.stat().st_size,
        added_by=who.name,
        added_by_id=who.person_id,
    )
    db.add(doc)
    db.flush()
    folder(settings, doc).mkdir(parents=True, exist_ok=True)
    part.rename(_original(settings, doc))
    audit.record(
        db,
        actor=who.name,
        actor_role="user",
        action="document.add",
        entity="project",
        entity_id=str(project.id),
        summary=f"Added the document {name} for the skills of {project.key}",
    )
    return doc


def _label(name: str, kind: str, others: set[str]) -> str:
    """What people see at a source. The first document of a project is its SWAD: LUMINA asks
    for that one."""
    stem = Path(name).stem
    if kind != "picture" and "SWAD" not in others and ("swad" in stem.lower() or not others):
        return "SWAD"
    label, n = stem[:60], 2
    while label in others:
        label, n = f"{stem[:60]} ({n})", n + 1
    return label


# -- reading -------------------------------------------------------------------------------
def read(
    settings: Settings, doc: ProjectDocument, model: skill_builder.Model, progress: Progress
) -> Document:
    """Its text, from the file the first time. :class:`CantRead` says what to do about it."""
    here = folder(settings, doc)
    done = here / "text.json"
    if done.is_file():
        return Document.from_json(json.loads(done.read_text(encoding="utf-8")))
    source = _original(settings, doc)
    reader.read(doc.kind, source, here)
    raw = json.loads((here / "document.json").read_text(encoding="utf-8"))
    if "document" in raw:
        found = Document.from_json(raw["document"])
    else:
        pages = pdf.Pages(**raw["pages"])
        texts = _read_pictures(source, here, pages.only_pictures, model, progress)
        if len(pages.only_pictures) == len(pages.texts) and not texts:
            raise CantRead(SCANNED.format(model=model.name))
        found = pdf.build(pages, texts)
    tmp = done.with_suffix(".tmp")
    tmp.write_text(json.dumps(found.to_json(), ensure_ascii=False), encoding="utf-8")
    tmp.rename(done)
    (here / "document.json").unlink(missing_ok=True)
    return found


def _read_pictures(
    source: Path, here: Path, numbers: list[int], model: skill_builder.Model, progress: Progress
) -> dict[int, str]:
    """What the model reads on the pages from a scanner. What it read stays, so that a restart
    doesn't begin again."""
    kept = here / "read"
    kept.mkdir(exist_ok=True)

    def one(n: int) -> str | None:
        path = kept / f"p{n}.txt"
        if path.is_file():
            return path.read_text(encoding="utf-8")
        text = skill_builder.read_page(model, (here / f"p{n}.png").read_bytes())
        if text is not None:
            path.write_text(text, encoding="utf-8")
        return text

    out: dict[int, str] = {}
    for at in range(0, len(numbers), BATCH):
        batch = numbers[at : at + BATCH]
        progress("Reads pages from a scanner", f"Page {at + 1} of {len(numbers)}")
        missing = [n for n in batch if not (here / f"p{n}.png").is_file()]
        if missing:
            reader.draw_pages(source, here, missing)
        with ThreadPoolExecutor(AT_ONCE) as pool:
            for n, text in zip(batch, pool.map(one, batch), strict=True):
                if text is not None:
                    out[n] = "" if text == "(empty)" else text
        if model.blind:
            break
    return out


def facts(found: Document) -> dict[str, Any]:
    return {
        "pages": found.pages,
        "chapters": len(found.chapters),
        "pictures": found.pictures,
        "lost": found.lost,
        "from_pictures": found.from_pictures,
        "unread": found.unread,
    }


def library(settings: Settings, docs: list[ProjectDocument]) -> Library:
    out = Library()
    for doc in docs:
        path = folder(settings, doc) / "text.json"
        if doc.status == DocumentStatus.ready and path.is_file():
            text = Document.from_json(json.loads(path.read_text(encoding="utf-8")))
            name = f"D{doc.number}"
            out.texts.append(Text(name, doc.label, doc.filename, text, path.parent))
    return out


def picture(settings: Settings, doc: ProjectDocument, key: str) -> bytes | None:
    """A picture of the document: ``p3``. Of a PDF, that is page 3."""
    if not re.fullmatch(r"p[0-9]{1,6}", key):
        return None
    here = folder(settings, doc)
    path = here / f"{key}.png"
    if not path.is_file():
        pages = (doc.facts or {}).get("pages") or 0
        if doc.kind != "pdf" or not 1 <= int(key[1:]) <= pages:
            return None
        try:
            reader.draw_pages(_original(settings, doc), here, [int(key[1:])])
        except CantRead as exc:
            log.warning("Page %s of document %s can't be drawn: %s", key, doc.id, exc)
            return None
    return path.read_bytes()


# -- removing ------------------------------------------------------------------------------
def remove(
    db: Session, settings: Settings, project: Project, doc: ProjectDocument, who: Caller, *,
    is_admin: bool,
) -> None:  # fmt: skip
    if not is_admin and not people.same(Caller(doc.added_by, doc.added_by_id), who):
        raise Forbidden(f"Only {doc.added_by} or an admin of this project can remove it.")
    doc.removed_at = datetime.now(UTC)
    audit.record(
        db,
        actor=who.name,
        actor_role="admin" if is_admin else "user",
        action="document.remove",
        entity="project",
        entity_id=str(project.id),
        summary=f"Removed the document {doc.filename} from the skill builder of {project.key}",
    )
    db.commit()
    shutil.rmtree(folder(settings, doc), ignore_errors=True)
