"""How busy the server is, as Linux says it in ``/proc``: also in a container that is the whole
server. Elsewhere nobody says it, and the Health page leaves it out."""

import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

PROC = Path("/proc")
A_MOMENT = 0.25  # seconds, for the first look: there is nothing to compare it with

_lock = threading.Lock()
_last: tuple[int, int] | None = None


@dataclass
class Load:
    cpu: float | None = None  # percent of all cores, since the last look
    memory: float | None = None  # percent
    memory_total: int = 0
    cores: int = 0


def _cpu_times() -> tuple[int, int] | None:
    """The time that the cores worked, and all their time, in ticks since the server started."""
    try:
        first = (PROC / "stat").read_text().split("\n", 1)[0].split()
        ticks = [int(n) for n in first[1:9]]  # guest time is in user time already
    except (OSError, ValueError):
        return None
    idle = ticks[3] + ticks[4]
    return sum(ticks) - idle, sum(ticks)


def _cpu() -> float | None:
    global _last
    with _lock:
        before = _last or _cpu_times()
        if _last is None:
            time.sleep(A_MOMENT)
        now = _cpu_times()
        if before is None or now is None:
            return None
        _last = now
    busy, whole = now[0] - before[0], now[1] - before[1]
    return round(100 * busy / whole, 1) if whole > 0 else None


def _memory() -> tuple[float | None, int]:
    try:
        lines = (PROC / "meminfo").read_text().splitlines()
        kb = {name: int(rest.split()[0]) for name, _, rest in (x.partition(":") for x in lines)}
        total, free = kb["MemTotal"], kb["MemAvailable"]
    except (OSError, ValueError, KeyError, IndexError):
        return None, 0
    return round(100 * (total - free) / total, 1), total * 1024


def now() -> Load:
    memory, total = _memory()
    return Load(cpu=_cpu(), memory=memory, memory_total=total, cores=os.cpu_count() or 0)
