"""The skills of projects, for admins (docs/20, F-49): all of them in one list, turning them on
and off, and approving or rejecting what people built in a chat (services/skill_chats.py).

An approved skill becomes part of the project's setup, like one that an admin uploads. Only that
skill goes live; other changes that wait in the setup go on waiting.
"""

import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, defer

from lumina import audit
from lumina.agentsetup import bundle as bb
from lumina.agentsetup import items, skill_text
from lumina.agentsetup import service as setup
from lumina.config import Settings
from lumina.errors import Conflict, Invalid, NotFound
from lumina.graphs.overview import Overview
from lumina.harness.skill_sources import PERSON, Sources
from lumina.models import (
    DocumentStatus,
    Investigation,
    Project,
    SkillChat,
    SkillChatItem,
    SkillStatus,
    SkillVersion,
)
from lumina.services import documents, skill_chats

log = logging.getLogger("lumina.project_skills")


@dataclass
class Row:
    """A skill of a project, wherever it came from."""

    project: Project
    name: str
    use_when: str
    in_use: bool
    on: bool
    chat: SkillChat | None = None
    used: SkillVersion | None = None  # the version in use, as it was approved
    last: SkillVersion | None = None  # the newest one, whatever became of it

    @property
    def waits(self) -> bool:
        return self.last is not None and self.last.status == SkillStatus.waiting

    @property
    def status(self) -> str:
        """draft, waiting, rejected, approved, off, or gone: approved, and an admin took it out."""
        if self.in_use:
            return "approved" if self.on else "off"
        if self.last is not None and self.last.status != SkillStatus.approved:
            return self.last.status
        return "gone"

    @property
    def change(self) -> str:
        """draft, waiting or rejected, for a version after the one that is in use."""
        newer = self.in_use and self.last is not None and self.last.status != SkillStatus.approved
        return self.last.status if newer and self.last else ""


def rows(db: Session, projects: list[Project]) -> list[Row]:
    """Every skill of these projects: those in use, and those that chats have written."""
    ids = [p.id for p in projects]
    live = skill_chats.live_skills(db, ids)
    chats: dict[uuid.UUID, list[SkillChat]] = {}
    found = db.scalars(
        select(SkillChat).where(SkillChat.project_id.in_(ids), SkillChat.skill_name != "")
    ).unique()
    for chat in found:
        chats.setdefault(chat.project_id, []).append(chat)
    versions: dict[uuid.UUID, list[SkillVersion]] = {}
    of = select(SkillChat.id).where(SkillChat.project_id.in_(ids))
    query = (
        select(SkillVersion)
        .where(SkillVersion.chat_id.in_(of))
        .order_by(SkillVersion.number)
        .options(defer(SkillVersion.sections), defer(SkillVersion.before))
    )
    for v in db.scalars(query):
        versions.setdefault(v.chat_id, []).append(v)
    out = []
    for p in projects:
        used, off = live.get(p.id, {}), skill_chats.turned_off(db, p.id)
        built = {c.skill_name: c for c in chats.get(p.id, [])}
        for name in sorted({*used, *built}):
            chat = built.get(name)
            mine = versions.get(chat.id, []) if chat else []
            last = mine[-1] if mine else None
            row = Row(
                project=p,
                name=name,
                use_when=used.get(name) or (last.use_when if last else ""),
                in_use=name in used,
                on=name in used and name not in off,
                chat=chat,
                used=skill_chats.version_in_use(chat, mine) if chat else None,
                last=last,
            )
            if row.in_use or last is not None:
                out.append(row)
    return out


def waiting(db: Session, projects: list[Project]) -> list[tuple[SkillChat, SkillVersion]]:
    """What people sent, the longest wait first. For the first page of LUMINA Admin."""
    found = db.execute(
        select(SkillChat, SkillVersion)
        .join(SkillVersion, SkillVersion.chat_id == SkillChat.id)
        .where(
            SkillChat.project_id.in_([p.id for p in projects]),
            SkillVersion.status == SkillStatus.waiting,
        )
        .order_by(SkillVersion.sent_at)
    )
    return [(chat, v) for chat, v in found.unique()]


# -- on and off ----------------------------------------------------------------------------
def switch(db: Session, project: Project, name: str, on: bool, *, actor: str, role: str) -> None:
    cfg = setup.get_config(db, project)
    if not setup.switch_skill(db, cfg, project, name, on, actor=actor, role=role):
        return
    chat = find_chat(db, project, name)
    if chat is not None:
        skill_chats.add_item(
            db, chat.id, "state", {"what": "on" if on else "off", "text": ""}, actor
        )
    db.commit()


# -- one skill -----------------------------------------------------------------------------
def find_chat(db: Session, project: Project, name: str, lock: bool = False) -> SkillChat | None:
    found = db.scalar(
        select(SkillChat.id).where(SkillChat.project_id == project.id, SkillChat.skill_name == name)
    )
    return skill_chats.get(db, found, lock=lock) if found else None


def _waiting_version(
    db: Session, project: Project, name: str, number: int, read: datetime | None
) -> tuple[SkillChat, list[SkillVersion]]:
    """``read``: ``changed_at`` of the text that the admin has in front of them. The same version
    can be taken back, changed and sent again meanwhile."""
    chat = find_chat(db, project, name, lock=True)
    if chat is None:
        raise NotFound(f"There is no skill {name} from a chat in {project.name}.")
    versions = skill_chats.versions_of(db, chat)
    last = versions[-1]
    if last.number != number or last.status != SkillStatus.waiting:
        raise Conflict("It doesn't wait any more: someone decided already, or took it back.")
    if read is not None and last.changed_at != read:
        raise Conflict("Someone changed the skill since you opened this page. Read it again.")
    return chat, versions


def _spec(name: str, v: SkillVersion) -> items.Spec:
    return items.Spec(
        kind=items.SKILL,
        name=name,
        description=v.use_when,
        text=skill_text.render(v.sections),
    )


def _put_live(
    db: Session,
    project: Project,
    chat: SkillChat,
    v: SkillVersion,
    ctx: bb.CheckContext,
    *,
    actor: str,
    role: str,
) -> None:
    cfg = setup.get_config(db, project)
    spec = _spec(chat.skill_name, v)
    setup.save_item(db, cfg, project, spec, ctx, live=True, actor=actor, role=role)
    chat.in_use = v.number


def approve(
    db: Session,
    project: Project,
    name: str,
    number: int,
    on: bool,
    ctx: bb.CheckContext,
    *,
    actor: str,
    role: str,
    read: datetime | None = None,
) -> None:
    chat, versions = _waiting_version(db, project, name, number, read)
    v = versions[-1]
    was_used = chat.in_use is not None and name in _names_in_use(db, project)
    _put_live(db, project, chat, v, ctx, actor=actor, role=role)
    cfg = setup.get_config(db, project)
    if not was_used and not on:
        setup.switch_skill(db, cfg, project, name, False, actor=actor, role=role)
    v.status, v.decided_by, v.decided_at = SkillStatus.approved, actor, datetime.now(UTC)
    _decided(db, chat, "approved", actor, version=number, change=was_used)
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="skill.approve",
        entity="project",
        entity_id=str(project.id),
        summary=f"Approved {'a change of ' if was_used else ''}the skill {name} for {project.key}",
        after={"skill": name, "version": number, "sent_by": v.sent_by},
    )
    db.commit()


def reject(
    db: Session, project: Project, name: str, number: int, reason: str, *, actor: str, role: str,
    read: datetime | None = None,
) -> None:  # fmt: skip
    reason = reason.strip()
    if not reason:
        raise Invalid("Say why, so that they know what to change.")
    chat, versions = _waiting_version(db, project, name, number, read)
    v = versions[-1]
    v.status, v.reason = SkillStatus.rejected, reason[:4000]
    v.decided_by, v.decided_at = actor, datetime.now(UTC)
    change = chat.in_use is not None
    _decided(db, chat, "rejected", actor, v.reason, version=number, change=change)
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="skill.reject",
        entity="project",
        entity_id=str(project.id),
        summary=f"Rejected {'a change of ' if change else ''}the skill {name} for {project.key}",
        after={"skill": name, "version": number, "reason": v.reason},
    )
    db.commit()


def edit(
    db: Session, project: Project, name: str, number: int, use_when: str, text: str, *, actor: str,
    read: datetime | None = None,
) -> None:  # fmt: skip
    """The admin changes what waits, instead of sending it back."""
    chat, versions = _waiting_version(db, project, name, number, read)
    v = versions[-1]
    if skill_chats.edited(v, use_when, text, actor):
        v.changed_by, v.changed_at = actor, datetime.now(UTC)
        skill_chats.add_item(db, chat.id, "state", {"what": "edited", "text": ""}, actor)
    db.commit()


def go_back(
    db: Session,
    project: Project,
    name: str,
    number: int,
    ctx: bb.CheckContext,
    *,
    actor: str,
    role: str,
) -> None:
    """Use another approved version again."""
    chat = find_chat(db, project, name, lock=True)
    versions = skill_chats.versions_of(db, chat) if chat else []
    v = next((x for x in versions if x.number == number), None)
    if chat is None or v is None or v.status != SkillStatus.approved:
        raise NotFound(f"There is no approved version {number} of {name}.")
    if chat.in_use == number and name in _names_in_use(db, project):
        raise Conflict(f"Version {number} is in use already.")
    before = chat.in_use
    _put_live(db, project, chat, v, ctx, actor=actor, role=role)
    _decided(db, chat, "back_to", actor, version=number, change=True)
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="skill.go_back",
        entity="project",
        entity_id=str(project.id),
        summary=f"Went back to version {number} of the skill {name} of {project.key}",
        before={"version": before},
        after={"version": number},
    )
    db.commit()


def _names_in_use(db: Session, project: Project) -> set[str]:
    return set(skill_chats.live_skills(db, [project.id]).get(project.id, {}))


def _decided(db: Session, chat: SkillChat, what: str, by: str, text: str = "", **more: Any) -> None:
    chat.news = True
    skill_chats.add_item(db, chat.id, "state", {"what": what, "text": text, **more}, by)


def try_it(
    db: Session,
    settings: Settings,
    project: Project,
    name: str,
    of: Investigation,
    *,
    actor: str,
    role: str,
) -> Investigation:
    """A copy of an investigation, run with this skill as it is now, also before it is approved."""
    chat = find_chat(db, project, name)
    versions = skill_chats.versions_of(db, chat) if chat else []
    v = skill_chats.current(versions, chat) if chat else None
    if v is None:
        raise NotFound(f"There is no skill {name} from a chat in {project.name}.")
    cfg = setup.get_config(db, project)
    return setup.start_test_run(
        db, settings, cfg, "live", of, actor=actor, role=role, skill=_spec(name, v)
    )


# -- what an admin should look at ----------------------------------------------------------
@dataclass
class Look:
    """Something worth a second look. The web app has the words for each ``kind``."""

    # person | answer | unknown | not_compared | no_document | no_graph | by_hand | gone
    kind: str
    text: str = ""
    detail: str = ""
    count: int = 0
    names: list[str] = field(default_factory=list)


def worth_a_look(
    db: Session, settings: Settings, chat: SkillChat, v: SkillVersion, used: SkillVersion | None
) -> list[Look]:
    """What the sources can't show by themselves: what only a person said, what was decided in
    the chat, and names that LUMINA can't find. For a change, only what it changes."""
    before = used.sections if used is not None and used is not v else []
    marked = skill_text.changed_lines(v.sections, before)
    lines = [
        x for i, s in enumerate(v.sections) for j, x in enumerate(s["lines"]) if (i, j) in marked
    ]
    out: list[Look] = []
    said = [x for x in lines if x["sources"] and all(o["kind"] == PERSON for o in x["sources"])]
    out += [
        Look("person", x["text"], names=list(dict.fromkeys(o["label"] for o in x["sources"])))
        for x in said[:6]
    ]
    if len(said) > 6:
        out.append(Look("more_person", count=len(said) - 6))
    since = used.decided_at if used is not None and used is not v else None
    out += _answers(db, chat, since, {o["ref"] for x in said[:6] for o in x["sources"]})
    if before:
        gone = skill_text.gone_lines(v.sections, before)
        out += [Look("gone", text) for text in gone[:6]]
    by_hand = skill_chats.changed_by_hand(db, chat, used) if used is not v else None
    if by_hand:
        out.append(Look("by_hand"))
    docs = documents.of_project(db, chat.project_id)
    has_graph = skill_chats.has_graph(db, settings, chat.project_id)
    said_by = {
        i.id: (i.by, i.data["text"]) for i in skill_chats.items_of(db, chat) if i.kind == "user"
    }
    words = skill_text.code_words([{"lines": lines}])
    graph = None
    try:
        graph = skill_chats.open_graph(db, settings, chat.project_id)
        library = documents.library(settings, docs)
        unknown = Sources(graph, library, said_by).unknown(
            words, Overview(graph) if graph else None
        )
        if unknown and (graph or library.texts):
            out.append(Look("unknown", names=unknown[:12], count=len(unknown)))
    except Exception:
        # A graph or a document that can't be read must not keep the skill from being opened.
        log.warning("The names in the skill %s can't be compared", chat.skill_name, exc_info=True)
        out.append(Look("not_compared"))
    finally:
        if graph:
            graph.close()
    if not before:
        if not has_graph:
            out.append(Look("no_graph"))
        if not any(d.status == DocumentStatus.ready for d in docs):
            out.append(Look("no_document"))
    return out


def _answers(db: Session, chat: SkillChat, since: datetime | None, listed: set[str]) -> list[Look]:
    """What people answered, except where the line that came of it is in the list already."""
    query = select(SkillChatItem).where(
        SkillChatItem.chat_id == chat.id, SkillChatItem.kind == "user"
    )
    if since is not None:
        query = query.where(SkillChatItem.created_at > since)
    first = db.scalar(
        select(func.min(SkillVersion.created_at)).where(SkillVersion.chat_id == chat.id)
    )
    out = []
    for i in db.scalars(query.order_by(SkillChatItem.id)):
        # Before there was a skill, the questions were about the components.
        if first is None or i.created_at < first:
            continue
        answers = i.data.get("answers") or []
        if len(answers) == 1 and f"said:{i.id}" in listed:
            continue
        for a in answers:
            out.append(Look("answer", a["answer"], a["question"], names=[i.by]))
    return out[-8:]
