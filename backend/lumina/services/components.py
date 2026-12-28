"""The components of a project: the parts of its software, by the names that people use, with
their code, log tags and chapters. The skill builder starts from them (docs/20)."""

import uuid
from collections.abc import Iterable
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lumina.documents.library import Library
from lumina.graphs.overview import Overview
from lumina.harness.skill_builder import ComponentIn
from lumina.models import Project, ProjectComponent

BY_LUMINA = "LUMINA"
MAX = 200
TAGS = 6  # of one folder


def of_project(db: Session, project_id: uuid.UUID) -> list[ProjectComponent]:
    c = ProjectComponent
    return list(
        db.scalars(select(c).where(c.project_id == project_id).order_by(func.lower(c.name)))
    )


def _key(name: str) -> str:
    return " ".join(name.split()).casefold()


def find(components: Iterable[ProjectComponent], name: str) -> ProjectComponent | None:
    """By its name, or by another name for it."""
    listed = list(components)
    wanted = _key(name)
    return next((c for c in listed if _key(c.name) == wanted), None) or next(
        (c for c in listed if wanted in {_key(a) for a in c.also}), None
    )


def _texts(values: Iterable[str], most: int = 40, length: int = 200) -> list[str]:
    """Without empty ones and without the same twice."""
    out: dict[str, str] = {}
    for v in values:
        text = " ".join(str(v).split())[:length]
        if text:
            out.setdefault(text.casefold(), text)
    return list(out.values())[:most]


# -- what the agent saves ------------------------------------------------------------------
def save(
    db: Session,
    project_id: uuid.UUID,
    given: list[ComponentIn],
    remove: list[str],
    overview: Overview | None,
    library: Library,
) -> str:
    """Write what fits, and say what doesn't."""
    listed = of_project(db, project_id)
    problems: list[str] = []
    for name in remove:
        gone = find(listed, name)
        if gone is None:
            problems.append(f"{name} isn't in the list")
            continue
        listed.remove(gone)
        db.delete(gone)
    saved = 0
    for x in given:
        name = " ".join(x.name.split())[:80]
        if not name:
            problems.append("a component without a name")
            continue
        c = find(listed, x.was or name) or find(listed, name)
        if c is None:
            if len(listed) >= MAX:
                problems.append(f"{name}: the list is full ({MAX})")
                continue
            c = ProjectComponent(project_id=project_id)
            db.add(c)
            listed.append(c)
        folders, tags, chapters = _known(x, name, overview, library, problems)
        c.name, c.also = name, [a for a in _texts(x.other_names) if _key(a) != _key(name)]
        c.folders, c.tags, c.chapters = folders, tags, chapters
        c.what = " ".join(x.what.split())[:600]
        c.gets_from, c.gives_to = _texts(x.gets_from, 12), _texts(x.gives_to, 12)
        c.changed_by, c.changed_at = BY_LUMINA, datetime.now(UTC)
        saved += 1
    out = f"Saved {saved} components"
    if remove:
        out += f", removed {len(remove) - sum('isn' in p for p in problems)}"
    if problems:
        out += ". Not taken: " + "; ".join(problems[:20])
    return f"{out}. The list has {len(listed)} now."


def _known(
    x: ComponentIn, name: str, overview: Overview | None, library: Library, problems: list[str]
) -> tuple[list[str], list[str], list[dict[str, str]]]:
    folders, tags, chapters = [], [], []
    for path in _texts(x.folders):
        clean = overview.clean(path) if overview else None
        if clean:
            folders.append(clean)
        else:
            problems.append(f"{name}: {path} isn't in the code graph")
    for tag in _texts(x.log_tags):
        if overview is not None and tag not in overview.tags:
            problems.append(f"{name}: no log message in the graph has the tag {tag}")
        else:
            tags.append(tag)
    for ref in _texts(x.chapters):
        found = library.chapter(ref)
        if found is None:
            problems.append(f"{name}: there is no chapter {ref}")
            continue
        text, c = found
        chapters.append(
            {"ref": f"doc:{text.name}/{c.key}", "label": f"{text.label} {c.number or c.title}"}
        )
    return folders, tags, chapters


# -- before a model has worked on them -----------------------------------------------------
def from_code(overview: Overview) -> list[ProjectComponent]:
    """What the folders of the code say, not saved."""
    return [
        ProjectComponent(
            id=uuid.uuid4(), name=name[:80], also=[], folders=[f.path],
            tags=[t for t, _ in f.tags.most_common(TAGS)], chapters=[], what="",
            gets_from=[], gives_to=[], changed_by=BY_LUMINA,
        )
        for name, f in sorted(overview.parts()[:MAX], key=lambda x: x[0].casefold())
    ]  # fmt: skip


def begin(db: Session, project_id: uuid.UUID, overview: Overview | None) -> None:
    """A project without a list gets one from its code, for the model to go on with."""
    if overview is None or of_project(db, project_id):
        return
    db.scalar(select(Project.id).where(Project.id == project_id).with_for_update())
    if not of_project(db, project_id):  # another chat was faster
        for c in from_code(overview):
            c.project_id = project_id
            db.add(c)
    db.commit()
