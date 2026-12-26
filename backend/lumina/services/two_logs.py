"""Both logs of a comparison side by side, for the page that shows them (docs/06).

The page asks with the two lines where the logs are lined up, so people can also line them up
somewhere else than the agent did. No model is needed for that.
"""

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from lumina.config import Settings
from lumina.errors import Invalid, NotFound
from lumina.harness import compare, good_run
from lumina.harness.logindex import LogIndex, LogQueryError
from lumina.models import Investigation
from lumina.services import investigations

NO_INDEX = "The logs aren't read into the index yet. Try again when the agent has started."
MAX_LINES = 1_000


@dataclass
class Around:
    before: float = compare.BEFORE
    after: float = compare.AFTER
    only: str = ""


def _index(inv: Investigation, settings: Settings) -> LogIndex:
    if why := investigations.no_log_text(inv):
        raise NotFound(why)
    try:
        return LogIndex(investigations.workspace(settings, inv.id) / ".lumina" / "logs.sqlite")
    except LogQueryError as exc:
        raise Invalid(NO_INDEX) from exc


def findings(db: Session, settings: Settings, inv_id: uuid.UUID) -> list[dict[str, Any]]:
    """What the agent said about each pair of logs, the latest last."""
    inv = investigations.get_investigation(db, inv_id)
    return list(good_run.load(investigations.workspace(settings, inv.id))["comparisons"])


def side_by_side(
    db: Session, settings: Settings, inv_id: uuid.UUID, good: str, problem: str, around: Around
) -> compare.Comparison:
    index = _index(investigations.get_investigation(db, inv_id), settings)
    try:
        return compare.compare(
            index, good, problem, before=around.before, after=around.after, only=around.only
        )
    except LogQueryError as exc:
        raise Invalid(str(exc)) from exc
    finally:
        index.close()


def lines(
    db: Session, settings: Settings, inv_id: uuid.UUID, zero: str, first: int, count: int
) -> list[compare.Step]:
    """Some lines of one log, with their times from line ``zero``."""
    index = _index(investigations.get_investigation(db, inv_id), settings)
    try:
        return compare.lines(index, zero, first, first + min(count, MAX_LINES) - 1)
    except LogQueryError as exc:
        raise Invalid(str(exc)) from exc
    finally:
        index.close()
