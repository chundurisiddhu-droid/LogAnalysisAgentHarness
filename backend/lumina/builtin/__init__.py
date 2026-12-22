"""LUMINA's own skills and sub-agents for the agents that build a fault tree, in the bundle
layout of the agent setup (``skills/<name>/SKILL.md``, ``subagents/<name>.md``).

RCA + FTA (phase 7) gets the files here. FTA on its own gets the ones in ``fta/``, written
for a tree that starts from the ticket and the code, and with logs the log-reading skill.

They are a layer under the global and project setups: a global or project skill or
sub-agent with the same name replaces LUMINA's. In the workspace they are under
``/skills/lumina/``. The evidence rules are not a skill: they stay in LUMINA's own prompt,
for the agent and every sub-agent, so no setup can replace them.
"""

from functools import cache
from pathlib import Path

from lumina.agentsetup import bundle as bb

HERE = Path(__file__).parent
FTA = HERE / "fta"
LOG_READING = "skills/log-reading/SKILL.md"


def _files(folder: Path) -> dict[str, str]:
    return {
        p.relative_to(folder).as_posix(): p.read_text(encoding="utf-8")
        for top in ("skills", "subagents")
        for p in sorted((folder / top).rglob("*.md"))
    }


@cache
def for_agent(agent: str, logs: bool = True) -> bb.Bundle:
    if agent == "rca_fta":
        return bb.parse(_files(HERE))
    if agent == "fta":
        files = _files(FTA)
        if logs:
            files[LOG_READING] = (HERE / LOG_READING).read_text(encoding="utf-8")
        return bb.parse(files)
    return bb.Bundle(files={})
