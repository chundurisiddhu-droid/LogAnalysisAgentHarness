"""LUMINA's own skills and sub-agents for RCA + FTA (phase 7), in the bundle layout of the
agent setup (``skills/<name>/SKILL.md``, ``subagents/<name>.md``).

They are a layer under the global and project setups: a global or project skill or
sub-agent with the same name replaces LUMINA's. In the workspace they are under
``/skills/lumina/``. The evidence rules are not a skill: they stay in LUMINA's own prompt,
for the agent and every sub-agent, so no setup can replace them.
"""

from functools import cache
from pathlib import Path

from lumina.agentsetup import bundle as bb

HERE = Path(__file__).parent
# Which agent types get the layer (phase 7: RCA + FTA only).
AGENTS = frozenset({"rca_fta"})


@cache
def bundle() -> bb.Bundle:
    files = {
        p.relative_to(HERE).as_posix(): p.read_text(encoding="utf-8")
        for p in sorted(HERE.rglob("*.md"))
    }
    return bb.parse(files)


def for_agent(agent: str) -> bb.Bundle:
    return bundle() if agent in AGENTS else bb.Bundle(files={})
