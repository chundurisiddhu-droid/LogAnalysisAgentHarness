"""Marking files as a good run: logs of the same steps from a run that worked (docs/06).

The mark is on the file and not on its place, because a file of an investigation keeps its path for
good. Everyone may change it, at the start and later. A turn works with the marks it started with;
``told_good_run`` is what the agent heard last, so the next turn tells it what changed.
"""

import uuid
from collections.abc import Iterable, Sequence

from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from lumina.errors import Invalid, NotFound
from lumina.harness import trace, turns
from lumina.models import AgentType, Investigation, InvestigationFile
from lumina.services.people import Caller

NO_PROBLEM = (
    "Every file is marked as a good run. LUMINA also needs a log of the run with the problem."
)
SHOWN = 200  # files named in one step of the trace


def path_of(f: InvestigationFile) -> str:
    return f"/inputs/{f.input_path}"


def check(files: Iterable[InvestigationFile], agent: str) -> None:
    """The older agents only compare a good run with something. The one flow can also check the
    expected path with it, while there is no log of the failure yet."""
    marks = [f.good_run for f in files]
    if agent != AgentType.flow and marks and all(marks):
        raise Invalid(NO_PROBLEM)


def mark(db: Session, inv: Investigation, by: Caller, paths: Sequence[str], good: bool) -> None:
    """Mark files as a good run, or take the mark away. The agent hears of it with its next turn."""
    turns.check_may_go_on(db, inv)
    known = {path_of(f): f for f in inv.files}
    files = []
    for path in dict.fromkeys(paths):
        found = known.get(path) or known.get(f"/inputs/{path}")
        if found is None:
            raise NotFound(f"{path} is not a log file of this investigation.")
        files.append(found)
    if not files:
        raise Invalid("Say which files.")
    changed = [f for f in files if f.good_run != good]
    for f in changed:
        f.good_run = good
    if not changed:
        db.commit()
        return
    if good:
        check(inv.files, inv.agent)
    trace.add(
        db,
        inv.id,
        None,
        "good_run_marked",
        {
            "by": by.name,
            "good_run": good,
            "files": [path_of(f) for f in changed[:SHOWN]],
            "count": len(changed),
        },
    )
    db.commit()
    trace.notify()


def changed(files: Iterable[InvestigationFile]) -> list[InvestigationFile]:
    """Files whose mark isn't what the agent heard last."""
    return [f for f in files if f.good_run != f.told_good_run]


def told(sessions: sessionmaker[Session], files: Iterable[InvestigationFile]) -> None:
    """The agent hears now of the marks as they were when these files were read."""
    ids: dict[bool, list[uuid.UUID]] = {True: [], False: []}
    for f in changed(files):
        ids[f.good_run].append(f.id)
    if not any(ids.values()):
        return
    with sessions() as db:
        for good, those in ids.items():
            if those:
                db.execute(
                    update(InvestigationFile)
                    .where(InvestigationFile.id.in_(those))
                    .values(told_good_run=good)
                )
        db.commit()
