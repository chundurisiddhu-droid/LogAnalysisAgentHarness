"""What the skill builder uses: model calls, tokens and cost, of one skill for the people who build
it, and of all of them for the admins (docs/20 "Calls, tokens and cost")."""

import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from lumina.models import Project, SkillChat, SkillUsage


@dataclass
class Sum:
    calls: int = 0
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    cost: float = 0.0
    cost_missing: bool = False
    chats: set[uuid.UUID] = field(default_factory=set)

    def add(self, row: SkillUsage) -> None:
        self.calls += row.calls
        self.input_tokens += row.input_tokens
        self.cached_tokens += row.cached_tokens
        self.output_tokens += row.output_tokens
        self.cost += float(row.cost)
        self.cost_missing = self.cost_missing or row.cost_missing
        self.chats.add(row.chat_id)


def total(rows: Iterable[SkillUsage]) -> Sum:
    out = Sum()
    for row in rows:
        out.add(row)
    return out


def by[K](rows: Iterable[SkillUsage], key: Callable[[SkillUsage], K]) -> dict[K, Sum]:
    """In the order in which each one comes first."""
    out: dict[K, Sum] = {}
    for row in rows:
        out.setdefault(key(row), Sum()).add(row)
    return out


def of_chat(db: Session, chat_id: uuid.UUID) -> list[SkillUsage]:
    """One row for each answer that called the model."""
    u = SkillUsage
    query = select(u).where(u.chat_id == chat_id, u.calls > 0).order_by(u.id)
    return list(db.scalars(query))


@dataclass
class Built:
    """What one skill, or the attempt to build one, has used."""

    chat_id: uuid.UUID
    project: Project
    skill_name: str  # empty: it never got one
    started_by: str
    gone: bool  # someone threw it away
    models: list[str]
    sum: Sum


@dataclass
class Page:
    rows: list[SkillUsage]
    built: list[Built]  # the most expensive one first


def of_projects(db: Session, projects: list[Project], days: int) -> Page:
    """Everything of these projects in the last days."""
    u, names = SkillUsage, {p.id: p for p in projects}
    since = datetime.now(UTC) - timedelta(days=days)
    rows = list(
        db.scalars(
            select(u)
            .where(u.project_id.in_(names), u.calls > 0, u.created_at >= since)
            .order_by(u.id)
        )
    )
    c = SkillChat
    chats = {
        i: (name, who)
        for i, name, who in db.execute(
            select(c.id, c.skill_name, c.started_by).where(c.project_id.in_(names))
        )
    }
    built = []
    for chat_id, used in by(rows, lambda r: r.chat_id).items():
        mine = [r for r in rows if r.chat_id == chat_id]
        name, started_by = chats.get(chat_id, (mine[-1].skill_name, mine[-1].started_by))
        built.append(
            Built(
                chat_id=chat_id,
                project=names[mine[0].project_id],
                skill_name=name,
                started_by=started_by,
                gone=chat_id not in chats,
                models=list(dict.fromkeys(r.model_name for r in mine)),
                sum=used,
            )
        )
    built.sort(key=lambda b: (-b.sum.cost, -b.sum.input_tokens))
    return Page(rows, built)
