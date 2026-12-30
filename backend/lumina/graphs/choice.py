"""Several versions of a project's code graph live at the same time (docs/08, F-57).

A LUMINA Admin switches it on for all projects. While it is off, one version is live and every new
investigation uses it. While it is on:

- each software version (1.2.2, 1.2.3) has one graph that people can choose when they start an
  investigation, and one of them is the default, which is chosen at first;
- a newer graph of a software version takes the place of the older one; a new software version joins
  the others and becomes the default, unless a person says otherwise;
- the version that the ticket names is found in the list (``find``).

In the database the default is the one with the status ``live``, and the others are ``retired`` with
``offered``. So whatever asks for "the live graph" means the default, and with the switch off, or in
an earlier release, one version is live as before.
"""

import re
import uuid
from collections.abc import Iterable, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from lumina import audit
from lumina.errors import Conflict
from lumina.models import AppSetting, GraphStatus, GraphVersion, Investigation

KEY = "graph_choice"  # in app_settings: {"on": true}
_BEFORE_NUMBER = re.compile(r"^\D+(?=\d)")


# -- the switch --------------------------------------------------------------------------
def is_on(db: Session) -> bool:
    row = db.get(AppSetting, KEY)
    return bool(row is not None and isinstance(row.value, dict) and row.value.get("on"))


def switch(db: Session, on: bool, *, actor: str, role: str) -> None:
    before = is_on(db)
    if before == on:
        return
    row = db.get(AppSetting, KEY)
    if row is None:
        db.add(AppSetting(key=KEY, value={"on": on}))
    else:
        row.value = {"on": on}
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="graph_choice.on" if on else "graph_choice.off",
        entity="settings",
        entity_id=KEY,
        summary="Several versions of a code graph at the same time: "
        + ("switched on, people choose one" if on else "switched off, the default is used"),
        before={"on": before},
        after={"on": on},
    )


# -- the names of software versions --------------------------------------------------------
def key(name: str) -> str:
    return " ".join(name.split()).casefold()


def _number(name: str) -> str:
    """ "IVI_1.2.2" and "v1.2.2" stand for 1.2.2. Empty when there is no number."""
    text = _BEFORE_NUMBER.sub("", key(name))
    return text if text[:1].isdigit() else ""


def find(names: Iterable[str], versions: Sequence[GraphVersion]) -> GraphVersion | None:
    """The first of ``versions`` that one of these names stands for. None when none does, or when
    LUMINA can't tell which: "1.2.2" with a graph of "Radio 1.2.2" and one of "Cluster 1.2.2"."""
    names = list(names)
    wanted = {key(n) for n in names} - {""}
    for v in versions:
        if key(v.software_version) in wanted:
            return v
    numbers = {_number(n) for n in names} - {""}
    same = [v for v in versions if _number(v.software_version) in numbers]
    clear = len({_number(v.software_version) for v in same}) == len(same)
    return same[0] if same and clear else None


# -- the versions that people can choose ---------------------------------------------------
def _others(db: Session, project_ids: Iterable[uuid.UUID]) -> list[GraphVersion]:
    return list(
        db.scalars(
            select(GraphVersion).where(
                GraphVersion.project_id.in_(list(project_ids)),
                GraphVersion.offered,
                GraphVersion.status == GraphStatus.retired,
            )
        )
    )


def _in_order(versions: Iterable[GraphVersion]) -> list[GraphVersion]:
    return sorted(versions, key=lambda v: (v.code_date, v.number), reverse=True)


def offered(db: Session, project_id: uuid.UUID) -> list[GraphVersion]:
    """The newest code first. Only the live version while it is switched off."""
    live = db.scalar(
        select(GraphVersion).where(
            GraphVersion.project_id == project_id, GraphVersion.status == GraphStatus.live
        )
    )
    if live is None or not is_on(db):
        return [live] if live else []
    return _in_order([live, *_others(db, [project_id])])


def by_project(
    db: Session, live: dict[uuid.UUID, GraphVersion]
) -> dict[uuid.UUID, list[GraphVersion]]:
    """For lists of projects: those where people have a choice. ``live`` is the default of each."""
    if not live or not is_on(db):
        return {}
    out: dict[uuid.UUID, list[GraphVersion]] = {}
    for v in _others(db, live):
        out.setdefault(v.project_id, [live[v.project_id]]).append(v)
    return {p: _in_order(versions) for p, versions in out.items()}


def same_software(db: Session, version: GraphVersion) -> GraphVersion | None:
    """The other version that people can choose for the same software. Graphs without a software
    version count as one software. None while it is switched off."""
    if not is_on(db):
        return None
    name = key(version.software_version)
    return next(
        (
            v
            for v in offered(db, version.project_id)
            if v.id != version.id and key(v.software_version) == name
        ),
        None,
    )


def was_live(db: Session, version: GraphVersion) -> bool:
    """People have worked with this software already. So a newer graph of it, such as one from the
    branch of an older release, only joins the others and doesn't become the default."""
    name = key(version.software_version)
    return any(
        key(software) == name
        for software in db.scalars(
            select(GraphVersion.software_version).where(
                GraphVersion.project_id == version.project_id,
                GraphVersion.live_at.is_not(None),
            )
        )
    )


def compared_with(
    db: Session, version: GraphVersion, live: GraphVersion | None
) -> GraphVersion | None:
    """What a new graph is compared with: the one whose place it would take, else the default."""
    return same_software(db, version) or live


# -- an investigation ----------------------------------------------------------------------
def other_software(logs_versions: list[str] | None, version: GraphVersion | None) -> str:
    """The software that the logs are from, when the graph is of another one; empty when it isn't,
    or when nobody knows."""
    if not logs_versions or version is None or not version.software_version:
        return ""
    return "" if find(logs_versions, [version]) else ", ".join(logs_versions)


TAKEN_OUT = "This software version can't be chosen any more. Choose another one."


def _wanted(db: Session, versions: list[GraphVersion], wanted: uuid.UUID) -> GraphVersion:
    chosen = next((v for v in versions if v.id == wanted), None)
    if chosen is None:
        raise Conflict(TAKEN_OUT)
    return chosen


def for_new(
    db: Session, project_id: uuid.UUID, wanted: uuid.UUID | None, in_ticket: list[str] | None
) -> tuple[GraphVersion | None, list[str] | None]:
    """The graph of a new investigation, and the software versions that its logs are from
    (``Investigation.logs_versions``). ``wanted``: what a person chose. Without it, the graph of the
    version that the ticket names, else the default."""
    versions = offered(db, project_id)
    live = next((v for v in versions if v.status == GraphStatus.live), None)
    chosen = _wanted(db, versions, wanted) if wanted else None
    if not is_on(db):
        return chosen or live, None
    names = [n for n in in_ticket or [] if n.strip()]
    chosen = chosen or find(names, versions) or live
    if not names and chosen is not None and chosen.software_version:
        names = [chosen.software_version]
    return chosen, names or None


def for_run(
    db: Session, of: Investigation, wanted: uuid.UUID | None
) -> tuple[uuid.UUID | None, list[str] | None]:
    """The same for another run of an investigation: the graph that it had, unless a person chose
    another one. The logs are the same, whatever the graph is."""
    if wanted is None or wanted == of.graph_version_id:
        return of.graph_version_id, of.logs_versions
    chosen = _wanted(db, offered(db, of.project_id), wanted)
    had = db.get(GraphVersion, of.graph_version_id) if of.graph_version_id else None
    names = of.logs_versions or ([had.software_version] if had and had.software_version else None)
    return chosen.id, names


def for_next_run(db: Session, of: Investigation) -> list[GraphVersion]:
    """What people can choose for another run: also the graph it had, when that one was taken out
    since. Empty when there is nothing to choose."""
    if not is_on(db):
        return []
    versions = offered(db, of.project_id)
    had = db.get(GraphVersion, of.graph_version_id) if of.graph_version_id else None
    if had is not None and had.status != GraphStatus.deleted and had not in versions:
        versions = _in_order([*versions, had])
    return versions if len(versions) > 1 else []
