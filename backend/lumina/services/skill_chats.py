"""The skill builder: chats that write a skill for a project (docs/20, F-49).

One chat builds one skill. The components and the documents belong to the project, so the next
chat starts with them. Each answer of LUMINA is a background job; what it does shows in the chat
at once. The skill has versions: only one that an admin approved gets into the project's setup
(services/project_skills.py), and it stays in use while the next one is written.
"""

import json
import logging
import uuid
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from lumina import audit, jobs
from lumina.agentsetup import bundle as bb
from lumina.agentsetup import items as setup_items
from lumina.agentsetup import service as setup
from lumina.agentsetup import skill_text
from lumina.config import Settings
from lumina.documents.chapters import CantRead
from lumina.errors import Conflict, Forbidden, Invalid, LuminaError, NotFound
from lumina.graphs import service as graphs
from lumina.graphs.overview import Overview
from lumina.graphs.query import GraphIndex
from lumina.harness import llm, output, skill_builder
from lumina.harness.endpoints import Endpoints
from lumina.harness.skill_sources import Sources, person
from lumina.models import (
    AppSetting,
    DocumentStatus,
    GraphVersion,
    Job,
    JobStatus,
    LlmModel,
    ModelProvider,
    Project,
    ProjectComponent,
    ProjectDocument,
    ProjectStatus,
    SkillChat,
    SkillChatItem,
    SkillChatStatus,
    SkillStatus,
    SkillUsage,
    SkillVersion,
    StepTime,
)
from lumina.services import components, documents, people
from lumina.services.people import Caller

log = logging.getLogger("lumina.skills")

JOB = "skill_chat"
WORKERS = 4  # answers at the same time; the others wait
SETTING = "skill_builder"
MAX_TEXT = 20_000
HISTORY_TOKENS = 40_000
MAX_INSTRUCTIONS = 6000

model_factory = llm.make_model  # tests replace it


# -- on and off ----------------------------------------------------------------------------
def is_on(db: Session) -> bool:
    setting = db.get(AppSetting, SETTING)
    return setting is None or bool(setting.value.get("on", True))


def switch(db: Session, on: bool, *, actor: str, role: str) -> None:
    if is_on(db) == on:
        return
    setting = db.get(AppSetting, SETTING)
    if setting is None:
        db.add(AppSetting(key=SETTING, value={"on": on}))
    else:
        setting.value = {"on": on}
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="skill_builder.switch",
        entity="settings",
        entity_id=SETTING,
        summary=f"Turned the skill builder {'on' if on else 'off'} for everyone",
        before={"on": not on},
        after={"on": on},
    )


def why_not(on: bool, project: Project) -> str:
    """Why nobody can build skills there now, or empty."""
    if not on:
        return "An admin turned the skill builder off."
    if project.status == ProjectStatus.locked:
        return f"This project is locked{': ' * bool(project.locked_reason)}{project.locked_reason}."
    if starts_with(project) is None:
        return "This project has no default model. The LUMINA Admin sets it."
    return ""


def _open(db: Session, project: Project) -> None:
    if reason := why_not(is_on(db), project):
        raise Conflict(reason)


# -- the model -----------------------------------------------------------------------------
def starts_with(project: Project) -> LlmModel | None:
    """The model of new skills: the one an admin chose for them, else the project's default."""
    found = (project.skill_model, project.default_model)
    return next((m for m in found if m is not None and m.enabled), None)


def model_of(chat: SkillChat) -> LlmModel | None:
    """Of the next answer."""
    if chat.model is not None and chat.model.enabled:
        return chat.model
    return starts_with(chat.project)


def _chosen(db: Session, model_id: uuid.UUID) -> LlmModel:
    model = db.get(LlmModel, model_id)
    if model is None or not model.enabled:
        raise Invalid("That model can't be used now. Choose another one.")
    return model


def choose_model(db: Session, chat_id: uuid.UUID, who: Caller, model_id: uuid.UUID) -> SkillChat:
    """From the next answer on."""
    chat = get(db, chat_id, lock=True)
    _open(db, chat.project)
    model = _chosen(db, model_id)
    if model_of(chat) is not model:
        last = db.scalar(
            select(SkillChatItem)
            .where(SkillChatItem.chat_id == chat.id)
            .order_by(SkillChatItem.id.desc())
            .limit(1)
        )
        if last is not None and last.kind == "state" and last.data["what"] == "model":
            db.delete(last)  # chosen again before anyone wrote: one line is enough
        _state_item(db, chat, "model", who.name, model.name)
    chat.model_id = model.id
    db.commit()
    db.refresh(chat)
    return chat


def set_start_model(
    db: Session, project: Project, model_id: uuid.UUID | None, *, actor: str, role: str
) -> None:
    """Which model new skills of a project start with. None: the project's default."""
    before = project.skill_model
    after = _chosen(db, model_id) if model_id else None
    if before is after:
        return
    project.skill_model_id = after.id if after else None
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="project.skill_model",
        entity="project",
        entity_id=str(project.id),
        summary=f"New skills of {project.key} start with "
        + (after.name if after else "the project's default model"),
        before={"model": before.name if before else ""},
        after={"model": after.name if after else ""},
    )
    db.commit()
    db.refresh(project)


# -- chats and versions --------------------------------------------------------------------
def get(db: Session, chat_id: uuid.UUID, lock: bool = False) -> SkillChat:
    query = select(SkillChat).where(SkillChat.id == chat_id)
    if lock:
        query = query.with_for_update(of=SkillChat).execution_options(populate_existing=True)
    chat = db.scalar(query)
    if chat is None or chat.project.deleted_at is not None:
        raise NotFound("That chat isn't there any more.")
    people.check_open(db, chat.project_id)
    return chat


def items_of(db: Session, chat: SkillChat) -> list[SkillChatItem]:
    i = SkillChatItem
    return list(db.scalars(select(i).where(i.chat_id == chat.id).order_by(i.id)))


def versions_of(db: Session, chat: SkillChat) -> list[SkillVersion]:
    v = SkillVersion
    return list(db.scalars(select(v).where(v.chat_id == chat.id).order_by(v.number)))


def version_in_use(chat: SkillChat, versions: list[SkillVersion]) -> SkillVersion | None:
    return next((v for v in versions if v.number == chat.in_use), None)


def current(versions: list[SkillVersion], chat: SkillChat) -> SkillVersion | None:
    """The version people work on, else the one in use."""
    last = versions[-1] if versions else None
    if last is not None and last.status == SkillStatus.approved:
        return version_in_use(chat, versions) or last
    return last


def started(chat: SkillChat, who: Caller | None) -> bool:
    return people.same(Caller(chat.started_by, chat.started_by_id), who)


def first_words(db: Session, chat_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    """How each chat began."""
    i = SkillChatItem
    first = (
        select(func.min(i.id)).where(i.chat_id.in_(chat_ids), i.kind == "user").group_by(i.chat_id)
    )
    rows = db.execute(select(i.chat_id, i.data).where(i.id.in_(first)))
    return {chat_id: " ".join(data["text"].split())[:200] for chat_id, data in rows}


def add_item(
    db: Session, chat_id: uuid.UUID, kind: str, data: dict[str, Any], by: str = ""
) -> SkillChatItem:
    item = SkillChatItem(chat_id=chat_id, kind=kind, data=data, by=by)
    db.add(item)
    db.execute(update(SkillChat).where(SkillChat.id == chat_id).values(updated_at=func.now()))
    db.flush()
    return item


def _state_item(
    db: Session, chat: SkillChat, what: str, by: str, text: str = "", **more: Any
) -> None:
    add_item(db, chat.id, "state", {"what": what, "text": text, **more}, by)


# -- talking -------------------------------------------------------------------------------
def start(
    db: Session, project: Project, who: Caller, text: str, *,
    files: list[uuid.UUID] | None = None, model_id: uuid.UUID | None = None, component: str = "",
) -> SkillChat:  # fmt: skip
    """Begin with what someone wants, their files and their model."""
    _open(db, project)
    if not text.strip():
        raise Invalid("Write which skill you need.")
    chosen = _chosen(db, model_id) if model_id else None
    chat = SkillChat(
        project_id=project.id,
        component=component[:80],
        started_by=who.name,
        started_by_id=who.person_id,
        model_id=chosen.id if chosen and chosen is not starts_with(project) else None,
    )
    db.add(chat)
    db.flush()
    db.refresh(chat)
    given, bad = _files(db, project, files)
    _user_says(db, chat, who, text, files=given)
    _say_unread(db, chat, bad)
    db.commit()
    jobs.wake()
    return chat


def add_document(
    db: Session, settings: Settings, project: Project, who: Caller, filename: str, part: Path
) -> ProjectDocument:
    """For all skills of the project. Which message it goes with, that message says."""
    _open(db, project)
    doc = documents.add(db, settings, project, who, filename, part)
    db.commit()
    jobs.wake()
    return doc


def _files(
    db: Session, project: Project, ids: list[uuid.UUID] | None
) -> tuple[list[dict[str, Any]], list[ProjectDocument]]:
    """The documents that someone gives with a message, as the message keeps them, and those that
    LUMINA can't read. They don't stop the others."""
    found = [documents.get(db, project, i) for i in ids or []]
    bad = [d for d in found if d.status == DocumentStatus.failed]
    good = [{"id": str(d.id), "name": d.filename, "size": d.size} for d in found if d not in bad]
    return good, bad


def _say_unread(db: Session, chat: SkillChat, bad: list[ProjectDocument]) -> None:
    for d in bad:
        _state_item(db, chat, "unread", "", f"{d.filename}: {d.error}")


def files_of(data: dict[str, Any]) -> list[dict[str, Any]]:
    """The files of a message. Until 0.35 a message had one at most."""
    return data.get("files") or ([data["file"]] if data.get("file") else [])


def _user_says(db: Session, chat: SkillChat, who: Caller, text: str, **more: Any) -> SkillChatItem:
    text = text.strip()
    if not text:
        raise Invalid("Write something first.")
    if len(text) > MAX_TEXT:
        raise Invalid(f"A message has at most {MAX_TEXT:,} characters. Add a long text as a file.")
    item = add_item(db, chat.id, "user", {"text": text, **more}, who.name)
    _go(db, chat)
    return item


def _go(db: Session, chat: SkillChat) -> None:
    """LUMINA answers. The caller commits and wakes the workers."""
    job = jobs.enqueue(db, JOB, {"chat_id": str(chat.id)})
    db.flush()
    chat.status, chat.stopping, chat.job_id = SkillChatStatus.working, False, job.id


def _may_talk(db: Session, chat: SkillChat) -> None:
    _open(db, chat.project)
    if chat.status == SkillChatStatus.working:
        raise Conflict("LUMINA is still working on its answer. Wait for it, or press Stop.")
    versions = versions_of(db, chat)
    if versions and versions[-1].status == SkillStatus.waiting:
        raise Conflict("An admin looks at the skill now. Take it back to change it.")


def write(
    db: Session, chat_id: uuid.UUID, who: Caller, text: str, *,
    answers: dict[str, Any] | None = None, files: list[uuid.UUID] | None = None, about: str = "",
) -> SkillChat:  # fmt: skip
    """A message, with files or about one line of the skill, or answers to the questions of one
    item: ``{item, picks: [answer or None]}``."""
    chat = get(db, chat_id, lock=True)
    _may_talk(db, chat)
    more: dict[str, Any] = {}
    given, bad = _files(db, chat.project, files)
    if given:
        more["files"] = given
        text = text.strip() or f"Use {'this file' if len(given) == 1 else 'these files'} too."
    if about.strip():
        more["about"] = about.strip()[:1000]
    if answers:
        asked = db.get(SkillChatItem, answers.get("item") or 0)
        if asked is None or asked.chat_id != chat.id or asked.kind != "ask":
            raise Invalid("Those questions aren't in this chat.")
        questions = asked.data["questions"]
        picks = [str(p).strip() if p else "" for p in answers.get("picks") or []][: len(questions)]
        said = [
            {"question": q["title"], "answer": p[:500]}
            for q, p in zip(questions, picks, strict=False)
            if p
        ]
        asked.data = {**asked.data, "picks": picks}
        more |= {"answers": said, "said": text.strip()}  # what was written besides
        lines = [f"{a['question']} {a['answer']}" for a in said]
        text = "\n".join([*lines, text.strip()]).strip()
        if not text:  # skipped, all of them: nothing to work on
            _state_item(db, chat, "skipped", who.name)
            db.commit()
            return chat
    _user_says(db, chat, who, text, **more)
    _say_unread(db, chat, bad)
    db.commit()
    jobs.wake()
    return chat


def stop(db: Session, chat_id: uuid.UUID) -> None:
    chat = get(db, chat_id, lock=True)
    if chat.status == SkillChatStatus.working:
        chat.stopping = True
    db.commit()


# -- the skill, by hand --------------------------------------------------------------------
def _writable(db: Session, chat: SkillChat, who: str) -> SkillVersion:
    """The version that a change goes into: the draft, or a new one after an approved one."""
    versions = versions_of(db, chat)
    now = current(versions, chat)
    if now is None:
        raise Conflict("There is no skill in this chat yet.")
    if now.status == SkillStatus.waiting:
        raise Conflict("An admin looks at the skill now. Take it back to change it.")
    if now.status == SkillStatus.approved:
        now = SkillVersion(
            chat_id=chat.id,
            number=versions[-1].number + 1,
            use_when=now.use_when,
            sections=now.sections,
            before=now.sections,
            changed_by=who,
        )
        db.add(now)
    now.status = SkillStatus.draft
    now.changed_by, now.changed_at = who, datetime.now(UTC)
    return now


def edited(v: SkillVersion, use_when: str, text: str, who: str) -> bool:
    """Take over a text that someone changed by hand. False: nothing is different."""
    use_when = " ".join(use_when.split())
    if not use_when or len(use_when) > 1024:
        raise Invalid("Say when the agent uses it, in at most 1,024 characters.")
    sections = skill_text.read_back(text, v.sections, person(who, "Changed the text by hand."))
    if not sections:
        raise Invalid("The skill has no text.")
    if use_when == v.use_when and sections == v.sections:
        return False
    v.before, v.use_when, v.sections = v.sections, use_when, sections
    return True


def edit(db: Session, chat_id: uuid.UUID, who: Caller, use_when: str, text: str) -> SkillChat:
    chat = get(db, chat_id, lock=True)
    _may_talk(db, chat)
    before = current(versions_of(db, chat), chat)
    v = _writable(db, chat, who.name)
    if not edited(v, use_when, text, who.name):
        db.rollback()
        return get(db, chat_id)
    _state_item(db, chat, "edited", who.name, change=before is not v)
    db.commit()
    return chat


def send(db: Session, chat_id: uuid.UUID, who: Caller, note: str) -> SkillChat:
    """To the admin, who approves or rejects it."""
    chat = get(db, chat_id, lock=True)
    _may_talk(db, chat)
    versions = versions_of(db, chat)
    v = current(versions, chat)
    if v is None or v.status == SkillStatus.approved:
        raise Conflict("There is nothing new to send.")
    used = version_in_use(chat, versions)
    if used and (used.use_when, used.sections) == (v.use_when, v.sections):
        raise Conflict("It is the same as the version in use. There is nothing to approve.")
    v.status = SkillStatus.waiting
    v.note, v.sent_by, v.sent_at = note.strip()[:2000], who.name, datetime.now(UTC)
    _state_item(db, chat, "sent", who.name, v.note, version=v.number, change=used is not None)
    audit.record(
        db,
        actor=who.name,
        actor_role="user",
        action="skill.send",
        entity="project",
        entity_id=str(chat.project_id),
        summary=f"Sent {'a change of ' if used else ''}the skill {chat.skill_name} of "
        f"{chat.project.key} to the admin",
        after={"skill": chat.skill_name, "version": v.number},
    )
    db.commit()
    return chat


def take_back(db: Session, chat_id: uuid.UUID, who: Caller) -> SkillChat:
    chat = get(db, chat_id, lock=True)
    versions = versions_of(db, chat)
    if not versions or versions[-1].status != SkillStatus.waiting:
        raise Conflict("An admin has decided already, or someone took it back.")
    versions[-1].status = SkillStatus.draft
    _state_item(db, chat, "taken_back", who.name)
    db.commit()
    return chat


def throw_away(db: Session, chat_id: uuid.UUID, who: Caller, *, is_admin: bool) -> bool:
    """The change that isn't approved, or the chat with its skill when none ever was. True: the
    chat is gone."""
    chat = get(db, chat_id, lock=True)
    if not is_admin and not started(chat, who):
        raise Forbidden(f"Only {chat.started_by} or an admin of this project can do that.")
    versions = versions_of(db, chat)
    if chat.in_use is not None:
        last = versions[-1]
        if last.status == SkillStatus.approved:
            raise Conflict("There is no change to throw away.")
        db.delete(last)
        _state_item(db, chat, "thrown_away", who.name, version=chat.in_use)
        db.commit()
        return False
    audit.record(
        db,
        actor=who.name,
        actor_role="admin" if is_admin else "user",
        action="skill.throw_away",
        entity="project",
        entity_id=str(chat.project_id),
        summary=f"Threw away a chat that built a skill for {chat.project.key}"
        + (f": {chat.skill_name}" if chat.skill_name else ""),
    )
    # What it has cost stays in the numbers.
    db.execute(
        update(SkillUsage)
        .where(SkillUsage.chat_id == chat.id)
        .values(skill_name=chat.skill_name, started_by=chat.started_by)
    )
    db.delete(chat)
    db.commit()
    return True


def seen(db: Session, chat_id: uuid.UUID, who: Caller) -> None:
    chat = get(db, chat_id)
    if chat.news and started(chat, who):
        chat.news = False
        db.commit()


# -- what the project has already ----------------------------------------------------------
def live_skills(db: Session, project_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict[str, str]]:
    """project -> name of each skill in its live setup -> when the agent uses it. Only the start
    of each SKILL.md is read: a setup can have 20 MB."""
    if not project_ids:
        return {}
    from sqlalchemy import text  # noqa: PLC0415

    rows = db.execute(
        text(
            "SELECT c.project_id, split_part(f.key, '/', 2), left(f.value, 6000) "
            "FROM agent_configs c "
            "JOIN agent_config_versions v ON v.config_id = c.id AND v.number = c.live_number "
            "CROSS JOIN LATERAL jsonb_each_text(v.files) AS f(key, value) "
            "WHERE c.project_id = ANY(:ids) AND f.key ~ '^skills/[^/]+/SKILL\\.md$'"
        ),
        {"ids": project_ids},
    )
    out: dict[uuid.UUID, dict[str, str]] = {}
    for project_id, name, start_of in rows:
        head, _, _ = bb.frontmatter(start_of)
        out.setdefault(project_id, {})[name] = str((head or {}).get("description") or "").strip()
    return out


def turned_off(db: Session, project_id: uuid.UUID) -> set[str]:
    cfg = setup.find_config(db, project_id)
    return set(cfg.off or []) if cfg else set()


def text_in_use(db: Session, chat: SkillChat) -> tuple[str, str] | None:
    """(when it is used, its text) as the agent gets it now, or None when it isn't there."""
    cfg = setup.find_config(db, chat.project_id)
    raw = setup.live_files(db, cfg).get(f"skills/{chat.skill_name}/SKILL.md") if cfg else None
    if raw is None:
        return None
    head, body, _ = bb.frontmatter(raw)
    return str((head or {}).get("description") or "").strip(), body.strip("\n")


def changed_by_hand(db: Session, chat: SkillChat, used: SkillVersion | None) -> str | None:
    """The text in use, when an admin changed it in the project's setup after it was approved."""
    now = text_in_use(db, chat) if used is not None else None
    if used is None or now is None:
        return None
    same = now == (used.use_when, skill_text.render(used.sections))
    return None if same else f"use_when: {now[0]}\n\n{now[1]}"


def _graph_of(db: Session, settings: Settings, project_id: uuid.UUID) -> GraphVersion | None:
    version = graphs.live(db, project_id)
    if version is None or not graphs.index_path(settings, version).is_file():
        return None
    return version


def has_graph(db: Session, settings: Settings, project_id: uuid.UUID) -> bool:
    return _graph_of(db, settings, project_id) is not None


def open_graph(db: Session, settings: Settings, project_id: uuid.UUID) -> GraphIndex | None:
    version = _graph_of(db, settings, project_id)
    return GraphIndex(graphs.index_path(settings, version)) if version else None


def components_of(db: Session, settings: Settings, project: Project) -> list[ProjectComponent]:
    """As LUMINA knows them, else what the folders of the code say."""
    if listed := components.of_project(db, project.id):
        return listed
    version = _graph_of(db, settings, project.id)
    return list(_from_code(graphs.index_path(settings, version))) if version else []


@lru_cache(maxsize=32)
def _from_code(index: Path) -> tuple[ProjectComponent, ...]:
    """A version of a graph never changes, and a big one takes a moment."""
    graph = GraphIndex(index)
    try:
        return tuple(components.from_code(Overview(graph)))
    finally:
        graph.close()


# -- the answer ----------------------------------------------------------------------------
class _Live:
    """What the agent does, in the database at once. Each step is a transaction of its own."""

    def __init__(
        self,
        sessions: sessionmaker[Session],
        chat_id: uuid.UUID,
        project_id: uuid.UUID,
        sources: Sources,
        overview: Overview | None,
    ) -> None:
        self.sessions, self.chat_id, self.project_id = sessions, chat_id, project_id
        self.sources, self.overview = sources, overview
        self.steps_id: int | None = None
        self.wrote = False  # the skill, in this answer

    def _here(self, db: Session) -> SkillChat:
        try:
            chat = get(db, self.chat_id, lock=True)
        except NotFound as exc:
            raise skill_builder.Stopped from exc
        if chat.stopping:
            raise skill_builder.Stopped
        return chat

    def step(self, text: str, detail: str = "") -> None:
        with self.sessions() as db:
            self._here(db)
            item = db.get(SkillChatItem, self.steps_id) if self.steps_id else None
            if item is None:
                item = add_item(db, self.chat_id, "steps", {"steps": [], "done": False})
                self.steps_id = item.id
            steps = list(item.data["steps"])
            if steps and steps[-1]["text"] == text:  # one after the other: one line
                old = steps[-1]["detail"]
                detail = detail if not old or old == detail else f"{old}; {detail}"[-300:]
                steps = steps[:-1]
            item.data = {**item.data, "steps": [*steps, {"text": text, "detail": detail}]}
            db.commit()

    def unread(self, text: str) -> None:
        """A file that nobody can read. The others and the answer go on."""
        with self.sessions() as db:
            _state_item(db, self._here(db), "unread", "", text)
            db.commit()

    def page(self, text: str, detail: str) -> None:
        """A step that counts: its detail is replaced."""
        with self.sessions() as db:
            self._here(db)
            item = db.get(SkillChatItem, self.steps_id) if self.steps_id else None
            steps = list(item.data["steps"]) if item else []
            if item and steps and steps[-1]["text"] == text:
                item.data = {**item.data, "steps": [*steps[:-1], {"text": text, "detail": detail}]}
                db.commit()
                return
        self.step(text, detail)

    def steps_done(self, db: Session) -> None:
        item = db.get(SkillChatItem, self.steps_id) if self.steps_id else None
        if item is not None:
            item.data = {**item.data, "done": True}

    def _item(self, kind: str, data: dict[str, Any]) -> None:
        with self.sessions() as db:
            self._here(db)
            self.steps_done(db)
            add_item(db, self.chat_id, kind, data)
            db.commit()

    def say(self, text: str) -> None:
        self._item("say", {"text": text})

    def ask(self, questions: list[dict[str, Any]]) -> None:
        self._item("ask", {"questions": questions})

    def save_components(self, given: list[skill_builder.ComponentIn], remove: list[str]) -> str:
        with self.sessions() as db:
            self._here(db)
            db.scalar(select(Project.id).where(Project.id == self.project_id).with_for_update())
            said = components.save(
                db, self.project_id, given, remove, self.overview, self.sources.library
            )
            db.commit()
        return said

    def write_skill(self, skill: skill_builder.SkillIn) -> str:
        with self.sessions() as db:
            chat = self._here(db)
            db.scalar(select(Project.id).where(Project.id == self.project_id).with_for_update())
            try:
                return self._write(db, chat, skill)
            except LuminaError as exc:
                db.rollback()
                return f"Not saved. {exc.message}"

    def _write(self, db: Session, chat: SkillChat, skill: skill_builder.SkillIn) -> str:
        name = setup_items.check_name(setup_items.SKILL, skill.name)
        if chat.in_use is not None and name != chat.skill_name:
            raise Invalid(f"The skill is in use as {chat.skill_name}, so it keeps that name.")
        if name != chat.skill_name and (taken := _taken(db, chat, name)):
            raise Invalid(taken)
        versions = versions_of(db, chat)
        used = version_in_use(chat, versions)
        if not versions:
            v = SkillVersion(chat_id=chat.id, number=1, use_when="", sections=[], changed_by="")
            v.changed_by = components.BY_LUMINA
            db.add(v)
        else:
            v = _writable(db, chat, components.BY_LUMINA)
        changed = len(skill_text.changed_lines(skill.sections, v.sections))
        if versions and not self.wrote:
            v.before = v.sections
        v.use_when, v.sections, self.wrote = skill.use_when, skill.sections, True
        chat.skill_name = name
        found = components.find(components.of_project(db, chat.project_id), skill.component)
        chat.component = found.name if found else skill.component[:80]
        db.commit()
        out = "Saved. People see it beside the chat."
        if used is not None:
            out += f" Version {used.number} stays in use until an admin approves this one."
        if versions:
            out += f" {changed} lines are new or changed."
        lost = self.sources.unknown(skill_text.code_words(skill.sections), self.overview)
        if lost:
            out += (
                " LUMINA finds these nowhere in the code graph, the documents or the chat: "
                + ", ".join(f"`{w}`" for w in lost[:20])
                + ". Correct them if they are wrong."
            )
        return out


def _taken(db: Session, chat: SkillChat, name: str) -> str:
    c = SkillChat
    other = db.scalar(
        select(c).where(c.project_id == chat.project_id, c.id != chat.id, c.skill_name == name)
    )
    if other is not None:
        return (
            f"There is a skill {name} already, from a chat of {other.started_by}. A change of it "
            "belongs in that chat. Take another name for another skill."
        )
    if name in live_skills(db, [chat.project_id]).get(chat.project_id, {}):
        return f"The project has a skill {name} already, which an admin added. Take another name."
    return ""


# -- what the model reads ------------------------------------------------------------------
def _state(
    db: Session, chat: SkillChat, listed: list[ProjectComponent], versions: list[SkillVersion]
) -> str:
    """Everything LUMINA knows when an answer begins, for the end of the prompt."""
    parts = [f"# The components of {chat.project.name}"]
    parts += [_component_line(c) for c in listed] or ["(none yet)"]
    if chat.component:
        parts.append(f"This chat is about the component {chat.component}.")
    cfg = setup.find_config(db, chat.project_id)
    if cfg and (rules := setup.live_files(db, cfg).get("AGENTS.md", "").strip()):
        parts += ["", "# What the agent is always told in this project", rules[:MAX_INSTRUCTIONS]]
    off = turned_off(db, chat.project_id)
    skills = live_skills(db, [chat.project_id]).get(chat.project_id, {})
    others = {n: use for n, use in skills.items() if n != chat.skill_name}
    if others:
        parts += ["", "# Its other skills. Don't repeat them; name them where they help"]
        parts += [f"- {n}{' (turned off)' if n in off else ''}: {u}" for n, u in others.items()]
    parts += ["", "# The skill of this chat"]
    now = current(versions, chat)
    if now is None:
        parts.append("(not written yet)")
        return "\n".join(parts)
    used = version_in_use(chat, versions)
    parts.append(f"Name: {chat.skill_name}. This is version {now.number} ({now.status}).")
    if used is not None and used is not now:
        parts.append(f"Version {used.number} is in use.")
    if now.reason and now.status != SkillStatus.approved:
        parts.append(f"An admin rejected it: {now.reason}")
    parts += [f"use_when: {now.use_when}", _with_sources(now.sections)]
    by_hand = changed_by_hand(db, chat, used)
    if by_hand:
        parts += [
            "",
            "An admin changed the text in use by hand. This is what the agent gets now. Keep these "
            "changes when you write the skill again:",
            by_hand,
        ]
    return "\n".join(parts)


def _component_line(c: ProjectComponent) -> str:
    facts = [
        (c.also, "also called"),
        (c.folders, "code"),
        (c.tags, "log tags"),
        ([x["ref"].removeprefix("doc:") for x in c.chapters], "chapters"),
        (c.gets_from, "gets from"),
        (c.gives_to, "gives to"),
    ]
    said = "; ".join(f"{word} {', '.join(values)}" for values, word in facts if values)
    out = f"- {c.name}: {said or 'nothing known'}."
    if c.what:
        out += f" {c.what}"
    if c.changed_by != components.BY_LUMINA:
        out += f" [{c.changed_by} wrote this: keep it]"
    return out


def _with_sources(sections: list[dict[str, Any]]) -> str:
    """The skill as the model wrote it, to change and give back."""
    plain = [
        {
            "title": s["title"],
            "numbered": s["numbered"],
            "lines": [
                {
                    "text": x["text"],
                    "sources": [
                        {"ref": o["ref"], "quote": o["text"] if o["kind"] != "code" else ""}
                        for o in x["sources"]
                    ],
                }
                for x in s["lines"]
            ],
        }
        for s in sections
    ]
    return "sections: " + json.dumps(plain, ensure_ascii=False)


STATES = {
    "start": "The chat begins.",  # until 0.35
    "skipped": "{by} doesn't know the answers. Leave these things open in the skill.",
    "unread": "LUMINA can't read a file, so nothing of it is in the documents: {text}",
    "sent": "{by} sent the skill to the admin. {text}",
    "taken_back": "{by} took the skill back from the admin.",
    "approved": "The admin {by} approved the skill.",
    "rejected": "The admin {by} rejected the skill and wrote: {text}",
    "edited": "{by} changed the text of the skill by hand.",
    "thrown_away": "{by} threw the change away. The version in use stays.",
    "back_to": "The admin {by} went back to an earlier version of the skill.",
    "on": "The admin {by} turned the skill on.",
    "off": "The admin {by} turned the skill off.",
    "stopped": "Someone stopped your last answer.",
}


def _history(items: list[SkillChatItem]) -> list[BaseMessage]:
    """The chat for the model, the newest part when it is long."""
    said: list[tuple[str, str]] = []
    for i in items:
        d = i.data
        if i.kind == "user":
            text = d["text"]
            if d.get("about"):
                text = f'About the line "{d["about"]}" of the skill: {text}'
            if files := files_of(d):
                text += f"\n(Added {', '.join(f['name'] for f in files)}.)"
            said.append(("human", f"[said:{i.id}] {i.by}: {text}"))
        elif i.kind == "say":
            said.append(("ai", d["text"]))
        elif i.kind == "ask":
            lines = [f"- {q['title']} ({' / '.join(q['options'])})" for q in d["questions"]]
            said.append(("ai", "I asked:\n" + "\n".join(lines)))
        elif i.kind == "state" and STATES.get(d["what"]):
            text = STATES[d["what"]].format(by=i.by, text=d.get("text") or "")
            said.append(("human", f"[LUMINA] {text.strip()}"))
        elif i.kind == "error":
            said.append(("human", "[LUMINA] Your last answer failed."))
    size, keep = 0, len(said)
    while keep and size < HISTORY_TOKENS:
        keep -= 1
        size += output.estimate_tokens(said[keep][1])
    out: list[BaseMessage] = []
    if keep:
        out.append(HumanMessage("[LUMINA] The chat is long. Its beginning is left out."))
    for who, text in said[keep:]:
        kind = HumanMessage if who == "human" else AIMessage
        if out and isinstance(out[-1], kind):
            out[-1] = kind(f"{out[-1].content}\n\n{text}")
        else:
            out.append(kind(text))
    if not out or isinstance(out[0], AIMessage):
        out.insert(0, HumanMessage("[LUMINA] The chat begins."))
    if isinstance(out[-1], AIMessage):
        out.append(HumanMessage("[LUMINA] Go on."))
    return out


# -- the job -------------------------------------------------------------------------------
def _begin(db: Session, chat: SkillChat, model: LlmModel) -> int:
    """The row that counts what this answer uses."""
    asked = _last_message(db, chat.id)
    data = asked.data if asked else {}
    step, said = "message", " ".join(data.get("text", "").split())[:120]
    if not versions_of(db, chat):
        step = "build"
    elif data.get("answers"):
        step = "answers"
    elif files_of(data):
        step = "files"
    row = SkillUsage(
        project_id=chat.project_id, chat_id=chat.id, step=step,
        said=said if step == "message" else "", model_name=model.name,
    )  # fmt: skip
    db.add(row)
    db.flush()
    return row.id


def _last_message(db: Session, chat_id: uuid.UUID) -> SkillChatItem | None:
    i = SkillChatItem
    of = select(i).where(i.chat_id == chat_id, i.kind == "user")
    return db.scalar(of.order_by(i.id.desc()).limit(1))


def _count(sessions: sessionmaker[Session], usage_id: int, used: skill_builder.Used) -> None:
    """At once, so that people see the numbers go up while LUMINA works."""
    u = SkillUsage
    values: dict[Any, Any] = {
        u.calls: u.calls + 1,
        u.input_tokens: u.input_tokens + used.input_tokens,
        u.cached_tokens: u.cached_tokens + used.cached_tokens,
        u.output_tokens: u.output_tokens + used.output_tokens,
    }
    if used.cost is None:
        values[u.cost_missing] = True
    else:
        values[u.cost] = u.cost + used.cost
    with sessions() as db:
        db.execute(update(u).where(u.id == usage_id).values(values))
        db.commit()


def _end(
    sessions: sessionmaker[Session], chat_id: uuid.UUID, error: str = "", stopped: bool = False
) -> None:
    """The answer is there, or won't come."""
    with sessions() as db:
        chat = db.scalar(
            select(SkillChat).where(SkillChat.id == chat_id).with_for_update(of=SkillChat)
        )
        if chat is None:
            return
        steps = db.scalars(
            select(SkillChatItem).where(
                SkillChatItem.chat_id == chat_id, SkillChatItem.kind == "steps"
            )
        )
        for item in steps:
            if not item.data.get("done"):
                item.data = {**item.data, "done": True}
        if error:
            add_item(db, chat_id, "error", {"text": error[:1500]})
        elif stopped:
            _state_item(db, chat, "stopped", "")
        chat.status, chat.stopping = SkillChatStatus.idle, False
        db.commit()


def _failed(ctx: jobs.JobContext, payload: dict[str, Any], message: str) -> None:
    _end(ctx.sessions, uuid.UUID(payload["chat_id"]), f"LUMINA couldn't answer: {message}")


def recover(db: Session) -> int:
    """At start-up: a chat whose job is gone for good doesn't wait for it any more."""
    alive = select(Job.id).where(Job.status.in_((JobStatus.queued, JobStatus.running)))
    stuck = db.scalars(
        select(SkillChat).where(
            SkillChat.status == SkillChatStatus.working, SkillChat.job_id.not_in(alive)
        )
    ).unique()
    count = 0
    for chat in stuck:
        chat.status, chat.stopping = SkillChatStatus.idle, False
        add_item(
            db, chat.id, "error", {"text": "LUMINA stopped while it worked on this. Write again."}
        )
        count += 1
    db.commit()
    return count


@jobs.handler(JOB, on_failure=_failed)
def answer(ctx: jobs.JobContext, payload: dict[str, Any]) -> None:
    chat_id = uuid.UUID(payload["chat_id"])
    with ctx.sessions() as db:
        try:
            chat = get(db, chat_id)
        except NotFound:
            return
        row = model_of(chat)
        if row is None:
            raise RuntimeError(f"{chat.project.name} has no default model any more.")
        endpoints = Endpoints(db, ctx.settings)
        chat.model_name = row.name
        usage_id = _begin(db, chat, row)
        db.commit()
        db.refresh(row)
        db.expunge(row)
    error, stopped = "", False
    try:
        if row.provider == ModelProvider.demo:
            from lumina.harness.demo_skill_builder import DemoSkillBuilder  # noqa: PLC0415

            chat_model: Any = DemoSkillBuilder(model_name=row.name)
        else:
            chat_model = model_factory(row, *endpoints.of(row))
        model = skill_builder.Model(
            chat_model,
            row.deployment,
            row.context_window,
            lambda used: _count(ctx.sessions, usage_id, used),
            lambda ms, problem: _measured(ctx.sessions, row.name, ms, problem),
            endpoint=str(row.endpoint_id or ""),
        )
        _answer(ctx, chat_id, model)
    except skill_builder.Stopped:
        stopped = True
    except (skill_builder.Failed, llm.EndpointNotReady, llm.ResponsesNotServed) as exc:
        error = str(exc)
    except Exception as exc:  # what the endpoint says is the useful part
        log.warning("An answer of the skill builder failed (%s)", row.name, exc_info=True)
        error = f"The answer failed: {type(exc).__name__}: {exc}"
    _end(ctx.sessions, chat_id, error, stopped)


def _measured(sessions: sessionmaker[Session], model: str, ms: int, problem: str) -> None:
    """The Health page takes it as an answer of the model, or as a failure."""
    with sessions() as db:
        db.add(StepTime(kind="skill_builder", name=model, ms=ms, problem=problem[:40]))
        db.commit()


def _answer(ctx: jobs.JobContext, chat_id: uuid.UUID, model: skill_builder.Model) -> None:
    settings = ctx.settings
    with ctx.sessions() as db:
        chat = get(db, chat_id)
        version = _graph_of(db, settings, chat.project_id)
        label = graphs.label(version) if version else ""
        graph = open_graph(db, settings, chat.project_id)
    try:
        overview = Overview(graph) if graph else None
        sources = Sources(graph)
        live = _Live(ctx.sessions, chat_id, chat.project_id, sources, overview)
        _read_new(ctx, live, model)
        with ctx.sessions() as db:
            chat = get(db, chat_id)
            components.begin(db, chat.project_id, overview)
            docs = documents.of_project(db, chat.project_id)
            sources.library = documents.library(settings, docs)
            items, versions = items_of(db, chat), versions_of(db, chat)
            sources.said = {i.id: (i.by, i.data["text"]) for i in items if i.kind == "user"}
            sources.known = [
                o for v in versions for s in v.sections for x in s["lines"] for o in x["sources"]
            ]
            listed = components.of_project(db, chat.project_id)
            state, history = _state(db, chat, listed, versions), _history(items)
            project = chat.project.name
            db.expunge_all()

        def draw(ref: str) -> bytes | None:
            name, _, key = ref.partition("/")
            doc = next((d for d in docs if f"D{d.number}".lower() == name.lower()), None)
            return documents.picture(settings, doc, key) if doc else None

        skill_builder.run(
            model,
            skill_builder.Work(live, sources, overview, draw),
            project=project,
            graph_label=label,
            state=state,
            history=history,
        )
    finally:
        if graph:
            graph.close()


def _read_new(ctx: jobs.JobContext, live: _Live, model: skill_builder.Model) -> None:
    """Read what was added to the project since the last answer. The files of the message show as
    steps in any case, so that people see that LUMINA has them all."""
    with ctx.sessions() as db:
        asked = _last_message(db, live.chat_id)
        given = {f["id"] for f in files_of(asked.data)} if asked else set()
        found = documents.of_project(db, live.project_id)
        db.expunge_all()
    for doc in found:
        new = doc.status == DocumentStatus.reading or (
            doc.status == DocumentStatus.scanned and not model.blind
        )
        if not new and str(doc.id) not in given:
            continue
        step = f"Reads {doc.filename}"
        live.step(step)
        if doc.status == DocumentStatus.ready:
            live.page(step, documents.in_words(doc.facts))
            continue
        try:
            text = documents.read(
                ctx.settings, doc, model, lambda detail, step=step: live.page(step, detail)
            )
        except CantRead as exc:
            live.unread(f"{doc.filename}: {exc}")
            with ctx.sessions() as db:
                if isinstance(exc, documents.OnlyPictures):
                    documents.needs_model(db, doc.id)  # another model may read it
                else:
                    documents.came_out(db, doc.id, None, str(exc))
            continue
        with ctx.sessions() as db:
            row = documents.came_out(db, doc.id, text)
            if row is not None:
                live.page(step, documents.in_words(row.facts))
