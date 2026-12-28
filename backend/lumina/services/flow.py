"""The one flow of an investigation (docs/16): which of its stages run.

Nobody picks a method. LUMINA looks at what an investigation has (a code graph, a good run, a log
of the failure) and picks the stages from that, so the same inputs always give the same stages.
The agent decides only how deep it goes inside a stage. The page, the agent's instructions, the
report and MCP all take the stages from here.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from lumina.errors import Invalid
from lumina.models import AgentType, Investigation, InvestigationFile, Project

PATH, GOOD_RUN, LOGS, DIVERGENCE, REPORT = "path", "good_run", "logs", "divergence", "report"
TITLES = {
    PATH: "Expected path and possible causes",
    GOOD_RUN: "Check the path with the good run",
    LOGS: "Check the logs against the path",
    DIVERGENCE: "Find where it went wrong and go deeper",
    REPORT: "Review and one report",
}
NO_GRAPH = "There is no code graph, so the path comes from the ticket"
NO_GOOD_RUN = "There is no good run: a log of the same steps that worked."
NO_LOGS = "There is no log of the failure."


@dataclass(frozen=True)
class Inputs:
    """What an investigation has to work with."""

    graph: bool = False
    good_run: bool = False
    failure: bool = False  # a log of the run with the problem

    @staticmethod
    def of(files: Iterable[InvestigationFile], graph: bool) -> "Inputs":
        marks = {f.good_run for f in files}
        return Inputs(graph, True in marks, False in marks)


@dataclass(frozen=True)
class Stage:
    id: str
    number: int
    title: str
    runs: bool
    note: str = ""  # why it is left out, or what it has to do without

    def dump(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "number": self.number,
            "title": self.title,
            "runs": self.runs,
            "note": self.note,
        }


def stages(has: Inputs) -> list[Stage]:
    """All five, in order, each with whether it runs."""
    graph = "" if has.graph else NO_GRAPH + (" and the logs." if has.failure else ".")
    runs = {
        PATH: (True, graph),
        GOOD_RUN: (has.good_run, "" if has.good_run else NO_GOOD_RUN),
        LOGS: (has.failure, "" if has.failure else NO_LOGS),
        DIVERGENCE: (has.failure, "" if has.failure else NO_LOGS),
        REPORT: (True, ""),
    }
    return [
        Stage(key, i, TITLES[key], on, note) for i, (key, (on, note)) in enumerate(runs.items(), 1)
    ]


def of(inv: Investigation) -> list[Stage]:
    """The stages of an investigation with the files it has now; none for the older agents."""
    if inv.agent != AgentType.flow:
        return []
    return stages(Inputs.of(inv.files, inv.graph_version_id is not None))


def agent_for(project: Project, wanted: str | None) -> str:
    """The agent of a new investigation: the one flow. Only a project whose admin switched
    ``agent_choice`` on, to compare, can have one of the older agents."""
    if not wanted or not project.agent_choice:
        return AgentType.flow
    if wanted not in {a.value for a in AgentType}:
        raise Invalid("The agent is one of: " + ", ".join(AgentType) + ".")
    return wanted
