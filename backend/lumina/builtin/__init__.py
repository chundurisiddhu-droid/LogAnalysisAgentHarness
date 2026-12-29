"""LUMINA's own skills and sub-agents, in the bundle layout of the agent setup
(``skills/<name>/SKILL.md``, ``subagents/<name>.md``).

The one flow gets the files in ``flow/``, and the scope sub-agent and the log-reading skill from
here, the same in every investigation. RCA + FTA (phase 7) gets the files here, and FTA on its own
the ones in ``fta/``, with logs also the log-reading skill: investigations of earlier releases go
on with them.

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
FLOW = HERE / "flow"
LOG_READING = "skills/log-reading/SKILL.md"
SCOPE = "subagents/scope.md"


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
    if agent == "flow":
        return bb.parse({**_files(FLOW), **_shared(SCOPE, LOG_READING)})
    if agent == "fta":
        return bb.parse({**_files(FTA), **_shared(LOG_READING, logs=logs)})
    return bb.Bundle(files={})


def _shared(*names: str, logs: bool = True) -> dict[str, str]:
    """Files of RCA + FTA that the others have too; FTA only when there are logs."""
    return {n: (HERE / n).read_text(encoding="utf-8") for n in names} if logs else {}
