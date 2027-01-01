"""How long requests take: counted in memory, written to the database about once a minute.

There are far too many requests to keep each one: pages and the API, MCP, every query to the
database, every call to a Jira or RTC. And percentiles can't be put together from other
percentiles. So LUMINA counts how many requests fell into each range of time, for each quarter of
an hour (:class:`lumina.models.RequestTime`). Counts can be added up for a day or a month, and a
percentile can then be read from them. The ranges grow by a fifth each, so what is read is at most
about a tenth beside the real value.
"""

import math
import threading
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session, sessionmaker

from lumina.models import RequestTime

WEB, MCP, DATABASE = "web", "mcp", "db"
TRACKER = "tracker:"  # with the id of the connection behind it
LIMITED = "limited:"  # with the name of a model: its endpoint answered 429, too many requests

QUARTER = timedelta(minutes=15)
FIRST = 0.1  # milliseconds; everything faster is in the first range
GROWTH = 1.2
LAST = 100  # over two hours


def range_of(ms: float) -> int:
    """The number of the range: range n ends at ``FIRST * GROWTH**n``."""
    if ms <= FIRST:
        return 0
    return min(LAST, math.ceil(math.log(ms / FIRST) / math.log(GROWTH)))


def percentile(ranges: Mapping[int, int], share: float) -> float | None:
    """The milliseconds that this share of the requests stayed under."""
    total = sum(ranges.values())
    if not total:
        return None
    wanted, before = share * total, 0
    for number in sorted(ranges):
        count = ranges[number]
        if count and before + count >= wanted:
            end = FIRST * GROWTH**number
            if number == 0:
                return end
            return end / GROWTH * GROWTH ** ((wanted - before) / count)
        before += count
    return FIRST * GROWTH ** max(ranges)


def quarter(at: datetime) -> datetime:
    """The start of the quarter of an hour."""
    return at.replace(minute=at.minute // 15 * 15, second=0, microsecond=0)


@dataclass
class Counted:
    count: int = 0
    failed: int = 0
    longest_ms: float = 0.0
    ranges: Counter[int] = field(default_factory=Counter)

    def add(self, other: "Counted") -> None:
        self.count += other.count
        self.failed += other.failed
        self.longest_ms = max(self.longest_ms, other.longest_ms)
        self.ranges.update(other.ranges)


class Meter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counted: dict[str, Counted] = {}
        self._connections = 0

    def add(self, kind: str, ms: float, failed: bool = False) -> None:
        number = range_of(ms)
        with self._lock:
            one = self._counted.setdefault(kind, Counted())
            one.count += 1
            one.failed += failed
            one.longest_ms = max(one.longest_ms, ms)
            one.ranges[number] += 1

    def connections(self, now: int) -> None:
        """So many connections to the database are in use."""
        if now > self._connections:
            self._connections = now

    def most_connections(self) -> int:
        """The most at one time since this was asked last."""
        most, self._connections = self._connections, 0
        return most

    def _take(self) -> dict[str, Counted]:
        with self._lock:
            taken, self._counted = self._counted, {}
        return taken

    def save(self, sessions: sessionmaker[Session]) -> None:
        """Write down what was counted since the last time. If that fails, it is kept for the next
        time."""
        taken = self._take()
        try:
            with sessions() as db:
                at = quarter(datetime.now(UTC))
                for kind, new in sorted(taken.items()):
                    row = db.get(RequestTime, (at, kind), with_for_update=True)
                    both = Counted() if row is None else _counted(row)
                    both.add(new)
                    if row is None:
                        row = RequestTime(at=at, kind=kind)
                        db.add(row)
                    row.count, row.failed = both.count, both.failed
                    row.longest_ms = both.longest_ms
                    row.ranges = {str(n): count for n, count in sorted(both.ranges.items())}
                db.commit()
        except Exception:
            with self._lock:
                for kind, new in taken.items():
                    self._counted.setdefault(kind, Counted()).add(new)
            raise


def _counted(row: RequestTime) -> Counted:
    ranges = Counter({int(n): count for n, count in row.ranges.items()})
    return Counted(row.count, row.failed, row.longest_ms, ranges)


meter = Meter()
