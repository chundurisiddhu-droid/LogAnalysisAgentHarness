"""The components of a project: the parts of its software, by the names that people use, with
their code, log tags and chapters. The skill builder starts from them (docs/20)."""

import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lumina.documents.library import Library
from lumina.errors import Conflict, Invalid, NotFound
from lumina.graphs.overview import Overview
from lumina.harness.skill_builder import ComponentIn
from lumina.harness.skill_sources import code_source
from lumina.models import Project, ProjectComponent

BY_LUMINA = "LUMINA"
MAX = 200
MESSAGES = 5


def of_project(db: Session, project_id: uuid.UUID) -> list[ProjectComponent]:
    c = ProjectComponent
    return list(
        db.scalars(
            select(c).where(c.project_id == project_id).order_by(c.decided, func.lower(c.name))
        )
    )


def get(db: Session, project: Project, component_id: uuid.UUID) -> ProjectComponent:
    c = db.get(ProjectComponent, component_id)
    if c is None or c.project_id != project.id:
        raise NotFound("That component isn't in the list any more.")
    return c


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
        c.decided = x.decided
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


# -- what people change --------------------------------------------------------------------
def put(
    db: Session,
    project: Project,
    c: ProjectComponent | None,
    values: dict[str, Any],
    overview: Overview | None,
    who: str,
) -> ProjectComponent:
    """Add a component, or change what is given of one."""
    listed = [x for x in of_project(db, project.id) if c is None or x.id != c.id]
    if "name" in values or c is None:
        name = " ".join(str(values.get("name") or "").split())
        if not name:
            raise Invalid("Give the component a name.")
        if any(_key(x.name) == _key(name) for x in listed):
            raise Conflict(f"There is a component {name} already.")
        values["name"] = name[:80]
    if c is None:
        if len(listed) >= MAX:
            raise Invalid(f"The list has at most {MAX} components.")
        c = ProjectComponent(
            project_id=project.id, also=[], folders=[], tags=[], chapters=[],
            gets_from=[], gives_to=[], what="",
        )  # fmt: skip
        db.add(c)
    if values.get("folders") is not None:
        folders = []
        for path in _texts(values["folders"]):
            clean = overview.clean(path) if overview else path
            if clean is None:
                raise Invalid(f"{path} isn't in the code graph. Check how it is written.")
            folders.append(clean)
        values["folders"] = folders
    for key in ("name", "folders"):
        if values.get(key) is not None:
            setattr(c, key, values[key])
    for key in ("also", "tags"):
        if values.get(key) is not None:
            setattr(c, key, _texts(values[key]))
    c.decided = True
    c.changed_by, c.changed_at = who, datetime.now(UTC)
    db.flush()
    return c


def details(c: ProjectComponent, overview: Overview | None) -> dict[str, Any]:
    """How much code and which log messages it has."""
    if overview is None or not (c.folders or c.tags):
        return {"files": 0, "messages": 0, "first": []}
    found, total = overview.messages(c.folders, c.tags, limit=MESSAGES * 6)
    first: dict[str, dict[str, Any]] = {}
    for s in found:
        source = code_source(s.node, s)
        first.setdefault(s.text, {"level": s.level, "text": s.text, "label": source["label"]})
    return {
        "files": overview.sizes(c.folders).files if c.folders else 0,
        "messages": total,
        "first": list(first.values())[:MESSAGES],
    }
