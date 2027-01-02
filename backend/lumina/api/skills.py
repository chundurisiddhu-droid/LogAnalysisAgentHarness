"""The skill builder (docs/20): chats in which people build a skill for a project, the project's
documents, and *All skills*, where admins approve, reject and switch them and see what they
cost."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select

from lumina.agentsetup import bundle as bb
from lumina.agentsetup import items as setup_items
from lumina.agentsetup import service as setup
from lumina.agentsetup import skill_text
from lumina.db import let_go
from lumina.errors import NotFound
from lumina.graphs import service as graphs
from lumina.harness import agent_setup, turns
from lumina.identity import (
    Admin,
    AdminContext,
    AppSettings,
    Db,
    OptionalAdmin,
    OptionalSignIn,
    User,
    not_allowed,
)
from lumina.models import (
    AdminRole,
    GraphVersion,
    Project,
    ProjectComponent,
    ProjectDocument,
    SkillChat,
    SkillChatItem,
    SkillChatStatus,
    SkillUsage,
    SkillVersion,
)
from lumina.schemas import (
    ComponentOut,
    ProjectRef,
    SkillAdminTextIn,
    SkillApproveIn,
    SkillBuilderHome,
    SkillChatBrief,
    SkillChatIn,
    SkillChatItemOut,
    SkillChatPage,
    SkillChatStarted,
    SkillCheckPage,
    SkillDocument,
    SkillGraph,
    SkillLook,
    SkillMessageIn,
    SkillModelIn,
    SkillModelSum,
    SkillNews,
    SkillNumbers,
    SkillNumbersModel,
    SkillNumbersProject,
    SkillNumbersSkill,
    SkillOnIn,
    SkillProject,
    SkillProjectPage,
    SkillRejectIn,
    SkillRow,
    SkillSection,
    SkillSendIn,
    SkillsPage,
    SkillStartModelIn,
    SkillStep,
    SkillSum,
    SkillTextIn,
    SkillTryIn,
    SkillUsageOut,
    SkillVersionBrief,
    SkillVersionOut,
)
from lumina.services import (
    components,
    documents,
    investigations,
    people,
    project_skills,
    projects,
    skill_chats,
    skill_numbers,
)
from lumina.services.people import Caller

router = APIRouter(prefix="/api/v1", tags=["skills"])

NO_CONTENT = status.HTTP_204_NO_CONTENT


# -- what goes out -------------------------------------------------------------------------
def _graph_out(version: GraphVersion | None) -> SkillGraph | None:
    return SkillGraph(number=version.number, code_date=version.code_date) if version else None


def _row_out(row: project_skills.Row, who: Caller | None = None) -> SkillRow:
    chat, v = row.chat, row.last
    return SkillRow(
        project_key=row.project.key,
        project_name=row.project.name,
        name=row.name,
        use_when=row.use_when,
        status=row.status,
        change=row.change,
        in_use=row.in_use,
        on=row.on,
        chat_id=chat.id if chat else None,
        started_by=chat.started_by if chat else "",
        sent_by=v.sent_by if v else "",
        sent_at=v.sent_at if v else None,
        decided_by=v.decided_by if v else "",
        decided_at=v.decided_at if v else None,
        reason=v.reason if v else "",
        note=v.note if v else "",
        news=bool(chat and chat.news and skill_chats.started(chat, who)),
    )


def _version_out(
    name: str, v: SkillVersion, before: list | None, use_before: str
) -> SkillVersionOut:
    """``before``: what to mark changes against, or None when all of it is new."""
    fresh = skill_text.changed_lines(v.sections, before) if before is not None else set()
    body = skill_text.render(v.sections)
    spec = setup_items.Spec(kind=setup_items.SKILL, name=name, description=v.use_when, text=body)
    built = setup_items.build(spec, {})
    return SkillVersionOut(
        number=v.number,
        status=v.status,
        use_when=v.use_when,
        use_when_changed=bool(use_before) and use_before != v.use_when,
        sections=[
            SkillSection(
                title=s["title"],
                numbered=s["numbered"],
                lines=[{**line, "fresh": (i, j) in fresh} for j, line in enumerate(s["lines"])],
            )
            for i, s in enumerate(v.sections)
        ],
        text=built[setup_items.main_of(setup_items.SKILL, name)],
        body=body,
        changed_by=v.changed_by,
        changed_at=v.changed_at,
        note=v.note,
        sent_by=v.sent_by,
        sent_at=v.sent_at,
        decided_by=v.decided_by,
        decided_at=v.decided_at,
        reason=v.reason,
    )


def _components_out(
    listed: list[ProjectComponent], skills: list[project_skills.Row]
) -> list[ComponentOut]:
    built: dict[uuid.UUID, str] = {}
    for row in sorted(skills, key=lambda r: not r.in_use):
        about = components.find(listed, row.chat.component) if row.chat else None
        if about is not None:
            built.setdefault(about.id, row.name)
    return [
        ComponentOut(
            name=c.name,
            also=c.also,
            folders=c.folders,
            tags=c.tags,
            chapters=c.chapters,
            skill=built.get(c.id, ""),
        )
        for c in listed
    ]


def _document_out(d: ProjectDocument, who: Caller | None) -> SkillDocument:
    return SkillDocument(
        id=d.id,
        name=f"D{d.number}",
        label=d.label,
        filename=d.filename,
        kind=d.kind,
        size=d.size,
        status=d.status,
        error=d.error,
        facts=d.facts,
        added_by=d.added_by,
        created_at=d.created_at,
        mine=people.same(Caller(d.added_by, d.added_by_id), who),
    )


def _item_out(i: SkillChatItem) -> SkillChatItemOut:
    out = SkillChatItemOut.model_validate(i)
    if i.kind == "user":
        out.data = {**i.data, "files": skill_chats.files_of(i.data)}
    return out


def _sum(found: skill_numbers.Sum) -> dict[str, Any]:
    return SkillSum.model_validate(found).model_dump()


def _usage_out(rows: list[SkillUsage]) -> SkillUsageOut:
    return SkillUsageOut(
        total=SkillSum.model_validate(skill_numbers.total(rows)),
        steps=[SkillStep.model_validate(r) for r in rows],
        models=[
            SkillModelSum(model_name=name, **_sum(found))
            for name, found in skill_numbers.by(rows, lambda r: r.model_name).items()
        ],
    )


# -- the start page ------------------------------------------------------------------------
@router.get("/skill-builder", response_model=SkillBuilderHome)
def home(db: Db) -> SkillBuilderHome:
    """The projects, their skills, and the chats of whoever asks that have no skill yet."""
    who, on = people.caller_of(db), skill_chats.is_on(db)
    listed = projects.list_projects(db)
    open_chats = db.scalars(
        select(SkillChat)
        .where(SkillChat.project_id.in_([p.id for p in listed]), SkillChat.skill_name == "")
        .order_by(SkillChat.updated_at.desc())
    ).unique()
    mine = [x for x in open_chats if skill_chats.started(x, who)]
    asked = skill_chats.first_words(db, [x.id for x in mine])
    return SkillBuilderHome(
        on=on,
        projects=[
            SkillProject(key=p.key, name=p.name, why_not=skill_chats.why_not(on, p)) for p in listed
        ],
        skills=[_row_out(r, who) for r in project_skills.rows(db, listed)],
        unfinished=[
            SkillChatBrief(
                id=x.id,
                project_key=x.project.key,
                project_name=x.project.name,
                asked=asked.get(x.id, ""),
                working=x.status == SkillChatStatus.working,
                updated_at=x.updated_at,
            )
            for x in mine
        ],
    )


@router.get("/projects/{key}/skill-builder", response_model=SkillProjectPage)
def project_page(key: str, db: Db, settings: AppSettings) -> SkillProjectPage:
    """What a skill of this project can start from: its components, documents and model."""
    p, who = projects.get_live_project_by_key(db, key), people.caller_of(db)
    return SkillProjectPage(
        key=p.key,
        name=p.name,
        why_not=skill_chats.why_not(skill_chats.is_on(db), p),
        graph=_graph_out(graphs.live(db, p.id)),
        components=_components_out(
            skill_chats.components_of(db, settings, p), project_skills.rows(db, [p])
        ),
        documents=[_document_out(d, who) for d in documents.of_project(db, p.id)],
        model=skill_chats.starts_with(p),
    )


@router.get("/skill-builder/news", response_model=SkillNews)
def news(db: Db) -> SkillNews:
    """For the badge in the menu."""
    who = people.caller_of(db)
    waiting = db.scalars(
        select(SkillChat)
        .join(Project, Project.id == SkillChat.project_id)
        .where(
            SkillChat.news.is_(True),
            Project.deleted_at.is_(None),
            people.opens(db, SkillChat.project_id),
        )
    ).unique()
    count = sum(skill_chats.started(c, who) for c in waiting)
    return SkillNews(on=skill_chats.is_on(db), news=count)


# -- a chat --------------------------------------------------------------------------------
def _chat(db: Db, key: str, chat_id: uuid.UUID) -> SkillChat:
    chat = skill_chats.get(db, chat_id)
    if chat.project.key != key.upper():
        raise NotFound(f"That chat isn't in the project {key.upper()}.")
    return chat


def _chat_page(db: Db, chat: SkillChat) -> SkillChatPage:
    who, p = people.caller_of(db), chat.project
    versions = skill_chats.versions_of(db, chat)
    now, used = skill_chats.current(versions, chat), skill_chats.version_in_use(chat, versions)
    row = next((r for r in project_skills.rows(db, [p]) if r.chat and r.chat.id == chat.id), None)
    out = None
    if now is not None:
        # A change: what is different from the version in use. Else what the last change did.
        base = used if used is not None and used is not now else None
        before = base.sections if base else None if now is used else now.before
        out = _version_out(chat.skill_name, now, before, base.use_when if base else "")
    return SkillChatPage(
        id=chat.id,
        project_key=p.key,
        project_name=p.name,
        why_not=skill_chats.why_not(skill_chats.is_on(db), p),
        skill_name=chat.skill_name,
        component=chat.component,
        status=chat.status,
        stopping=chat.stopping,
        started_by=chat.started_by,
        mine=skill_chats.started(chat, who),
        news=chat.news,
        in_use=chat.in_use,
        skill_status=row.status if row else "",
        change=row.change if row else "",
        items=[_item_out(i) for i in skill_chats.items_of(db, chat)],
        graph=_graph_out(graphs.live(db, p.id)),
        documents=[_document_out(d, who) for d in documents.of_project(db, p.id)],
        skill=out,
        model=skill_chats.model_of(chat),
        usage=_usage_out(skill_numbers.of_chat(db, chat.id)),
        created_at=chat.created_at,
    )


@router.post("/projects/{key}/skill-chats", response_model=SkillChatStarted, status_code=201)
def start_chat(key: str, body: SkillChatIn, user: User, db: Db) -> SkillChatStarted:
    """Say which skill you need. LUMINA reads the code graph and the documents, and writes it."""
    chat = skill_chats.start(
        db, projects.get_live_project_by_key(db, key), user, body.text,
        files=body.documents, model_id=body.model_id, component=body.component,
    )  # fmt: skip
    return SkillChatStarted(id=chat.id)


@router.get("/projects/{key}/skill-chats/{chat_id}", response_model=SkillChatPage)
def get_chat(key: str, chat_id: uuid.UUID, db: Db) -> SkillChatPage:
    return _chat_page(db, _chat(db, key, chat_id))


@router.post("/projects/{key}/skill-chats/{chat_id}/messages", response_model=SkillChatPage)
def write(key: str, chat_id: uuid.UUID, body: SkillMessageIn, user: User, db: Db) -> SkillChatPage:
    """Say something, add documents, or answer questions. LUMINA works on it after this."""
    _chat(db, key, chat_id)
    chat = skill_chats.write(
        db, chat_id, user, body.text,
        answers=body.answers.model_dump() if body.answers else None,
        files=body.documents, about=body.about,
    )  # fmt: skip
    return _chat_page(db, chat)


@router.put("/projects/{key}/skill-chats/{chat_id}/model", response_model=SkillChatPage)
def choose_model(
    key: str, chat_id: uuid.UUID, body: SkillModelIn, user: User, db: Db
) -> SkillChatPage:
    """Which model works on this skill, from the next answer on."""
    _chat(db, key, chat_id)
    return _chat_page(db, skill_chats.choose_model(db, chat_id, user, body.model_id))


@router.post("/projects/{key}/skill-chats/{chat_id}/stop", status_code=NO_CONTENT)
def stop(key: str, chat_id: uuid.UUID, _: User, db: Db) -> Response:
    _chat(db, key, chat_id)
    skill_chats.stop(db, chat_id)
    return Response(status_code=NO_CONTENT)


@router.post("/projects/{key}/skill-chats/{chat_id}/seen", status_code=NO_CONTENT)
def seen(key: str, chat_id: uuid.UUID, user: User, db: Db) -> Response:
    """Whoever started it has seen what the admin decided."""
    _chat(db, key, chat_id)
    skill_chats.seen(db, chat_id, user)
    return Response(status_code=NO_CONTENT)


@router.put("/projects/{key}/skill-chats/{chat_id}/skill", response_model=SkillChatPage)
def edit_skill(
    key: str, chat_id: uuid.UUID, body: SkillTextIn, user: User, db: Db
) -> SkillChatPage:
    """Change the text of the skill by hand."""
    _chat(db, key, chat_id)
    return _chat_page(db, skill_chats.edit(db, chat_id, user, body.use_when, body.text))


@router.post("/projects/{key}/skill-chats/{chat_id}/send", response_model=SkillChatPage)
def send(key: str, chat_id: uuid.UUID, body: SkillSendIn, user: User, db: Db) -> SkillChatPage:
    """Send the skill to the admin, who approves or rejects it."""
    _chat(db, key, chat_id)
    return _chat_page(db, skill_chats.send(db, chat_id, user, body.note))


@router.post("/projects/{key}/skill-chats/{chat_id}/take-back", response_model=SkillChatPage)
def take_back(key: str, chat_id: uuid.UUID, user: User, db: Db) -> SkillChatPage:
    _chat(db, key, chat_id)
    return _chat_page(db, skill_chats.take_back(db, chat_id, user))


@router.delete("/projects/{key}/skill-chats/{chat_id}", response_model=SkillChatPage | None)
def throw_away(
    key: str, chat_id: uuid.UUID, user: User, db: Db, ctx: OptionalSignIn
) -> SkillChatPage | None:
    """Throw away a change that isn't approved, or the whole chat when no version ever was."""
    chat = _chat(db, key, chat_id)
    gone = skill_chats.throw_away(db, chat_id, user, is_admin=_is_admin(ctx, chat.project))
    return None if gone else _chat_page(db, skill_chats.get(db, chat_id))


# -- the documents of a project ------------------------------------------------------------
@router.get("/projects/{key}/documents", response_model=list[SkillDocument])
def list_documents(key: str, db: Db) -> list[SkillDocument]:
    """What the skills of this project can be built from, besides the code graph."""
    project, who = projects.get_live_project_by_key(db, key), people.caller_of(db)
    return [_document_out(d, who) for d in documents.of_project(db, project.id)]


@router.post("/projects/{key}/documents", response_model=SkillDocument, status_code=201)
async def add_document(
    key: str,
    request: Request,
    user: User,
    db: Db,
    settings: AppSettings,
    filename: Annotated[str, Query(min_length=1, max_length=300)],
) -> SkillDocument:
    """Add a document (raw bytes), such as the SWAD, for the skills of this project."""
    project = await run_in_threadpool(projects.get_live_project_by_key, db, key)
    documents.check_name(filename)
    await let_go(db)
    part, _ = await documents.receive(settings, request.stream())
    try:
        doc = await run_in_threadpool(
            skill_chats.add_document, db, settings, project, user, filename, part
        )
    finally:
        part.unlink(missing_ok=True)
    return await run_in_threadpool(_document_out, doc, user)


@router.delete("/projects/{key}/documents/{document_id}", status_code=NO_CONTENT)
def remove_document(
    key: str, document_id: uuid.UUID, user: User, db: Db, settings: AppSettings, ctx: OptionalSignIn
) -> Response:
    """Delete its files. Skills that cite it keep the words they cite."""
    project = projects.get_live_project_by_key(db, key)
    doc = documents.get(db, project, document_id)
    documents.remove(db, settings, project, doc, user, is_admin=_is_admin(ctx, project))
    return Response(status_code=NO_CONTENT)


@router.get("/projects/{key}/documents/{document_id}/pictures/{picture}")
def document_picture(
    key: str, document_id: uuid.UUID, picture: str, db: Db, settings: AppSettings
) -> Response:
    """A picture of a document, or a page of a PDF: ``p12``."""
    from lumina.documents import pictures  # noqa: PLC0415

    project = projects.get_live_project_by_key(db, key)
    data = documents.picture(settings, documents.get(db, project, document_id), picture)
    if data is None:
        raise NotFound("That picture isn't there.")
    return Response(
        data,
        media_type=pictures.media_type(data),
        headers={"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"},
    )


# -- All skills: for admins ----------------------------------------------------------------
def _is_admin(ctx: AdminContext | None, project: Project) -> bool:
    if ctx is None:
        return False
    return ctx.role == AdminRole.lumina_admin or (
        ctx.role == AdminRole.project_admin and ctx.project_id == str(project.id)
    )


def _as_admin(db: Db, key: str, ctx: AdminContext | None) -> tuple[Project, AdminContext]:
    project = projects.get_live_project_by_key(db, key)
    if ctx is None:
        raise not_allowed(db, "Sign in as Project Admin of this project, or as LUMINA Admin first.")
    if not _is_admin(ctx, project):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "This needs the Project Admin of this project."
        )
    return project, ctx


def _skills_page(db: Db, listed: list[Project], can_switch: bool) -> SkillsPage:
    return SkillsPage(
        on=skill_chats.is_on(db),
        can_switch=can_switch,
        projects=[ProjectRef.model_validate(p) for p in listed],
        skills=[_row_out(r) for r in project_skills.rows(db, listed)],
    )


@router.get("/admin/skills", response_model=SkillsPage)
def all_skills(db: Db, _: Admin) -> SkillsPage:
    """The skills of every project."""
    return _skills_page(db, projects.list_projects(db), can_switch=True)


@router.put("/admin/skill-builder", response_model=SkillsPage)
def switch_builder(body: SkillOnIn, db: Db, admin: Admin) -> SkillsPage:
    """Let people build skills in chats, or not. The skills stay as they are."""
    skill_chats.switch(db, body.on, actor=admin.actor, role=admin.role)
    db.commit()
    return _skills_page(db, projects.list_projects(db), can_switch=True)


@router.get("/projects/{key}/skills", response_model=SkillsPage)
def skills_of(key: str, db: Db, ctx: OptionalSignIn, admin: OptionalAdmin) -> SkillsPage:
    project, _ = _as_admin(db, key, ctx)
    return _skills_page(db, [project], can_switch=admin is not None)


@router.get("/admin/skills/usage", response_model=SkillNumbers)
def numbers(
    db: Db,
    _: Admin,
    days: Annotated[int, Query(ge=1, le=3660)] = 30,
    project: Annotated[str, Query(max_length=40)] = "",
) -> SkillNumbers:
    """Calls, tokens and cost of the skill builder, of all projects or of one."""
    listed = projects.list_projects(db)
    if project:
        listed = [p for p in listed if p.key == project.upper()]
    page = skill_numbers.of_projects(db, listed, days)
    of_project = skill_numbers.by(page.rows, lambda r: r.project_id)
    states = {r.chat.id: r.status for r in project_skills.rows(db, listed) if r.chat}
    return SkillNumbers(
        total=SkillSum.model_validate(skill_numbers.total(page.rows)),
        projects=[
            SkillNumbersProject(
                key=p.key,
                name=p.name,
                skills=len(found.chats),
                skill_model=p.skill_model,
                default_model=p.default_model,
                **_sum(found),
            )
            for p in listed
            for found in [of_project.get(p.id, skill_numbers.Sum())]
        ],
        models=[
            SkillNumbersModel(model_name=name, skills=len(found.chats), **_sum(found))
            for name, found in skill_numbers.by(page.rows, lambda r: r.model_name).items()
        ],
        skills=[
            SkillNumbersSkill(
                project_key=b.project.key,
                project_name=b.project.name,
                name=b.skill_name,
                started_by=b.started_by,
                status="thrown_away" if b.gone else states.get(b.chat_id, "none"),
                models=b.models,
                **_sum(b.sum),
            )
            for b in page.built
        ],
    )


@router.put("/admin/projects/{key}/skill-model", status_code=NO_CONTENT)
def start_model(key: str, body: SkillStartModelIn, db: Db, admin: Admin) -> Response:
    """The model that new skills of this project start with."""
    project = projects.get_live_project_by_key(db, key)
    skill_chats.set_start_model(db, project, body.model_id, actor=admin.actor, role=admin.role)
    return Response(status_code=NO_CONTENT)


def _check(db: Db, settings: AppSettings, project: Project, name: str) -> SkillCheckPage:
    chat = project_skills.find_chat(db, project, name)
    row = next((r for r in project_skills.rows(db, [project]) if r.name == name), None)
    versions = skill_chats.versions_of(db, chat) if chat else []
    used = skill_chats.version_in_use(chat, versions) if chat else None
    v = skill_chats.current(versions, chat) if chat else None
    if chat is None or v is None or row is None:
        raise NotFound(f"There is no skill {name} from a chat in {project.name}.")
    base = used if used is not None and used is not v else None
    found = [o for s in v.sections for x in s["lines"] for o in x["sources"]]
    labels = {
        f"D{d.number}": d.label
        for d in db.scalars(select(ProjectDocument).where(ProjectDocument.project_id == project.id))
    }
    sources = [
        o["kind"]
        if o["kind"] in ("code", "person")
        else labels.get(o["ref"].removeprefix("doc:").partition("/")[0], "")
        for o in found
    ]
    looks = project_skills.worth_a_look(db, settings, chat, v, used)
    return SkillCheckPage(
        row=_row_out(row),
        component=chat.component,
        skill=_version_out(name, v, base.sections if base else None, base.use_when if base else ""),
        in_use=chat.in_use if row.in_use else None,
        versions=[
            SkillVersionBrief(
                number=x.number,
                status=x.status,
                sent_by=x.sent_by,
                decided_by=x.decided_by,
                decided_at=x.decided_at,
            )
            for x in versions
        ],
        look=[SkillLook(**x.__dict__) for x in looks],
        sources=[s for s in dict.fromkeys(sources) if s],
        documents=[_document_out(d, None) for d in documents.of_project(db, project.id)],
    )


@router.get("/projects/{key}/skills/{name}", response_model=SkillCheckPage)
def check_skill(
    key: str, name: str, db: Db, settings: AppSettings, ctx: OptionalSignIn
) -> SkillCheckPage:
    """A skill from a chat, with what an admin should look at before approving it."""
    project, _ = _as_admin(db, key, ctx)
    return _check(db, settings, project, name)


@router.put("/projects/{key}/skills/{name}/on", status_code=NO_CONTENT)
def switch_skill(key: str, name: str, body: SkillOnIn, db: Db, ctx: OptionalSignIn) -> Response:
    """Turn a skill on or off for this project. Investigations take it from their next turn on."""
    project, who = _as_admin(db, key, ctx)
    project_skills.switch(db, project, name, body.on, actor=who.actor, role=who.role)
    return Response(status_code=NO_CONTENT)


def _check_ctx(db: Db, project: Project) -> bb.CheckContext:
    return setup.check_context(db, setup.get_config(db, project), agent_setup.SUBAGENT_TOOLS)


@router.post("/projects/{key}/skills/{name}/approve", response_model=SkillCheckPage)
def approve(
    key: str, name: str, body: SkillApproveIn, db: Db, settings: AppSettings, ctx: OptionalSignIn
) -> SkillCheckPage:
    """Make it one of the project's skills, turned on or off. A change replaces the version in
    use."""
    project, who = _as_admin(db, key, ctx)
    project_skills.approve(
        db, project, name, body.number, body.on, _check_ctx(db, project),
        actor=who.actor, role=who.role, read=body.read,
    )  # fmt: skip
    return _check(db, settings, project, name)


@router.post("/projects/{key}/skills/{name}/reject", response_model=SkillCheckPage)
def reject(
    key: str, name: str, body: SkillRejectIn, db: Db, settings: AppSettings, ctx: OptionalSignIn
) -> SkillCheckPage:
    """Say why. Whoever sent it sees that, and can change the skill and send it again."""
    project, who = _as_admin(db, key, ctx)
    project_skills.reject(
        db, project, name, body.number, body.reason, actor=who.actor, role=who.role, read=body.read
    )
    return _check(db, settings, project, name)


@router.put("/projects/{key}/skills/{name}/text", response_model=SkillCheckPage)
def edit_waiting(
    key: str, name: str, body: SkillAdminTextIn, db: Db, settings: AppSettings, ctx: OptionalSignIn
) -> SkillCheckPage:
    """Change the text of a skill that waits, before approving it."""
    project, who = _as_admin(db, key, ctx)
    project_skills.edit(
        db, project, name, body.number, body.use_when, body.text, actor=who.actor, read=body.read
    )
    return _check(db, settings, project, name)


@router.post("/projects/{key}/skills/{name}/use/{number}", response_model=SkillCheckPage)
def use_version(
    key: str, name: str, number: int, db: Db, settings: AppSettings, ctx: OptionalSignIn
) -> SkillCheckPage:
    """Go back to a version that was approved before."""
    project, who = _as_admin(db, key, ctx)
    project_skills.go_back(
        db, project, name, number, _check_ctx(db, project), actor=who.actor, role=who.role
    )
    return _check(db, settings, project, name)


@router.post("/projects/{key}/skills/{name}/try", response_model=SkillChatStarted, status_code=201)
def try_skill(
    key: str, name: str, body: SkillTryIn, db: Db, settings: AppSettings, ctx: OptionalSignIn
) -> SkillChatStarted:
    """Run a copy of an investigation with this skill, before anyone gets it. The id is the
    copy's."""
    project, who = _as_admin(db, key, ctx)
    of = investigations.get_investigation(db, body.investigation_id)
    if of.test_run or of.project_id != project.id:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Pick a real investigation of this project."
        )
    inv = project_skills.try_it(db, settings, project, name, of, actor=who.actor, role=who.role)
    db.commit()
    turns.wake()
    return SkillChatStarted(id=inv.id)
