"""LUMINA Admin routes. All but status need a LUMINA Admin."""

import uuid
from collections.abc import Sequence
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from lumina.files.rules import FileRules
from lumina.harness import config as hconfig
from lumina.harness import decision
from lumina.identity import Admin, AppSettings, Db, OpenDb
from lumina.mcp import keys as mcp_keys
from lumina.models import AuditEvent, LlmEndpoint, McpKey, Project, Tracker
from lumina.schemas import (
    AdminHome,
    AdminSessionOut,
    AdminStatus,
    AuditEventOut,
    AuditPage,
    Contact,
    DecisionOut,
    DecisionProjectIn,
    DecisionProjectOut,
    DecisionSettings,
    FileRulesIn,
    FileRulesOut,
    HarnessSettings,
    LlmEndpointCreate,
    LlmEndpointOut,
    LlmEndpointState,
    LlmEndpointTest,
    LlmEndpointTry,
    LlmEndpointUpdate,
    LlmModelCreate,
    LlmModelOut,
    LlmModelRef,
    LlmModelTry,
    LlmModelUpdate,
    McpKeyCreate,
    McpKeyCreated,
    McpKeyMakers,
    McpKeyOut,
    OutputCheckOut,
    OutputCheckPage,
    ProjectAdminOut,
    ProjectCreate,
    ProjectLock,
    ProjectRef,
    ProjectUpdate,
    TrackerCreate,
    TrackerOut,
    TrackerTestOut,
    TrackerUpdate,
)
from lumina.services import (
    admin_home,
    contact,
    decisions,
    llm_endpoints,
    llm_models,
    logins,
    people,
    projects,
    ticket_tags,
    trackers,
)

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])
# Not behind identity.caller: the sign-in page asks before anyone has signed in.
open_router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


# --- Who is here ----------------------------------------------------------------------
# Signing in and out is in logins.py.


@open_router.get("/status", response_model=AdminStatus)
def admin_status(db: OpenDb) -> AdminStatus:
    return AdminStatus(has_login=logins.an_admin_exists(db))


@router.get("/session", response_model=AdminSessionOut)
def current_session(admin: Admin) -> AdminSessionOut:
    login = admin.here.login if admin.here else None
    return AdminSessionOut(
        role=admin.role,
        actor=admin.actor,
        expires_at=admin.expires_at,
        by_password=admin.by_password,
        login_id=login.login_id if login else "",
        shared=bool(login and login.shared),
    )


# --- Projects -------------------------------------------------------------------------


def _project_out(db: Db, project: Project) -> ProjectAdminOut:
    out = ProjectAdminOut.model_validate(project)
    from lumina.api.public import graph_brief  # noqa: PLC0415
    from lumina.graphs import service as graphs  # noqa: PLC0415

    out.graph = graph_brief(graphs.live(db, project.id))
    return out


@router.get("/projects", response_model=list[ProjectAdminOut])
def list_projects(db: Db, _: Admin, include_deleted: bool = False) -> list[ProjectAdminOut]:
    return [
        _project_out(db, p) for p in projects.list_projects(db, include_deleted=include_deleted)
    ]


@router.post("/projects", response_model=ProjectAdminOut, status_code=status.HTTP_201_CREATED)
def create_project(body: ProjectCreate, admin: Admin, db: Db) -> ProjectAdminOut:
    project = projects.create_project(db, body, admin)
    db.commit()
    return _project_out(db, project)


@router.get("/projects/{project_id}", response_model=ProjectAdminOut)
def get_project(project_id: uuid.UUID, _: Admin, db: Db) -> ProjectAdminOut:
    return _project_out(db, projects.get_project(db, project_id))


@router.patch("/projects/{project_id}", response_model=ProjectAdminOut)
def update_project(
    project_id: uuid.UUID, body: ProjectUpdate, admin: Admin, db: Db
) -> ProjectAdminOut:
    project = projects.update_project(db, project_id, body, admin)
    db.commit()
    return _project_out(db, project)


@router.post("/projects/{project_id}/lock", response_model=ProjectAdminOut)
def lock_project(project_id: uuid.UUID, body: ProjectLock, admin: Admin, db: Db) -> ProjectAdminOut:
    project = projects.lock_project(db, project_id, body.reason, admin)
    db.commit()
    return _project_out(db, project)


@router.post("/projects/{project_id}/unlock", response_model=ProjectAdminOut)
def unlock_project(project_id: uuid.UUID, admin: Admin, db: Db) -> ProjectAdminOut:
    project = projects.unlock_project(db, project_id, admin)
    db.commit()
    return _project_out(db, project)


@router.delete("/projects/{project_id}", response_model=ProjectAdminOut)
def delete_project(
    project_id: uuid.UUID,
    admin: Admin,
    db: Db,
    keep_reports: Annotated[
        bool, Query(description="Keep the project's reports readable (true) or delete them.")
    ],
) -> ProjectAdminOut:
    project = projects.delete_project(db, project_id, keep_reports, admin)
    db.commit()
    return _project_out(db, project)


# --- Jira and RTC connections -----------------------------------------------------------


def _tracker_out(
    tracker: Tracker, users: Sequence[Project] = (), state: dict[str, Any] | None = None
) -> TrackerOut:
    return TrackerOut(
        **{
            key: getattr(tracker, key)
            for key in TrackerOut.model_fields
            if key not in ("has_secret", "projects", "state")
        },
        has_secret=tracker.secret_encrypted is not None,
        projects=[ProjectRef.model_validate(p) for p in users],
        state=state,
    )


@router.get("/trackers", response_model=list[TrackerOut])
def list_trackers(_: Admin, db: Db) -> list[TrackerOut]:
    users, said = trackers.projects_by_tracker(db), trackers.states(db)
    return [
        _tracker_out(t, users.get(t.id, ()), said.get(t.id)) for t in trackers.list_trackers(db)
    ]


@router.post("/trackers", response_model=TrackerOut, status_code=status.HTTP_201_CREATED)
def create_tracker(body: TrackerCreate, admin: Admin, db: Db, settings: AppSettings) -> TrackerOut:
    tracker = trackers.create_tracker(db, settings, body, admin)
    db.commit()
    db.refresh(tracker)
    return _tracker_out(tracker)


@router.patch("/trackers/{tracker_id}", response_model=TrackerOut)
def update_tracker(
    tracker_id: uuid.UUID, body: TrackerUpdate, admin: Admin, db: Db, settings: AppSettings
) -> TrackerOut:
    tracker = trackers.update_tracker(db, settings, tracker_id, body, admin)
    db.commit()
    db.refresh(tracker)
    users, said = trackers.projects_by_tracker(db), trackers.states(db)
    return _tracker_out(tracker, users.get(tracker.id, ()), said.get(tracker.id))


@router.delete("/trackers/{tracker_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_tracker(tracker_id: uuid.UUID, admin: Admin, db: Db) -> None:
    trackers.delete_tracker(db, tracker_id, admin)
    db.commit()


@router.post("/trackers/{tracker_id}/test", response_model=TrackerTestOut)
def test_tracker(
    tracker_id: uuid.UUID, admin: Admin, db: Db, settings: AppSettings
) -> TrackerTestOut:
    """Always 200: ok, or why not."""
    ok, message = trackers.test_tracker(db, settings, tracker_id, admin)
    db.commit()
    return TrackerTestOut(ok=ok, message=message)


@router.post("/projects/{project_id}/ticket-tag/check", response_model=TrackerTestOut)
def check_ticket_tag(
    project_id: uuid.UUID, _: Admin, db: Db, settings: AppSettings
) -> TrackerTestOut:
    """Asks the project's Jira or RTC if the service account may change tickets. Always 200: yes,
    or why not."""
    ok, message = ticket_tags.check(db, settings, project_id)
    return TrackerTestOut(ok=ok, message=message)


# --- File rules --------------------------------------------------------------------------


def _rules_out(project: Project) -> FileRulesOut:
    rules = projects.get_file_rules(project).to_json()
    return FileRulesOut(
        **rules,
        is_default=project.file_rules is None,
        defaults=FileRulesIn(**FileRules().to_json()),
    )


@router.get("/projects/{project_id}/file-rules", response_model=FileRulesOut)
def get_file_rules(project_id: uuid.UUID, _: Admin, db: Db) -> FileRulesOut:
    return _rules_out(projects.get_project(db, project_id))


@router.put("/projects/{project_id}/file-rules", response_model=FileRulesOut)
def put_file_rules(project_id: uuid.UUID, body: FileRulesIn, admin: Admin, db: Db) -> FileRulesOut:
    project = projects.set_file_rules(db, project_id, body.model_dump(), admin)
    db.commit()
    return _rules_out(project)


@router.delete("/projects/{project_id}/file-rules", response_model=FileRulesOut)
def reset_file_rules(project_id: uuid.UUID, admin: Admin, db: Db) -> FileRulesOut:
    project = projects.set_file_rules(db, project_id, None, admin)
    db.commit()
    return _rules_out(project)


# --- Models and limits ----------------------------------------------------------------


@router.get("/models", response_model=list[LlmModelOut])
def list_models(_: Admin, db: Db) -> list[LlmModelOut]:
    return [LlmModelOut.model_validate(m) for m in llm_models.list_models(db)]


@router.post("/models", response_model=LlmModelOut, status_code=status.HTTP_201_CREATED)
def create_model(body: LlmModelCreate, admin: Admin, db: Db) -> LlmModelOut:
    model = llm_models.create_model(db, body, admin)
    db.commit()
    return LlmModelOut.model_validate(model)


@router.patch("/models/{model_id}", response_model=LlmModelOut)
def update_model(model_id: uuid.UUID, body: LlmModelUpdate, admin: Admin, db: Db) -> LlmModelOut:
    model = llm_models.update_model(db, model_id, body, admin)
    db.commit()
    db.refresh(model)
    return LlmModelOut.model_validate(model)


@router.post("/models/test", response_model=TrackerTestOut)
def try_model(body: LlmModelTry, admin: Admin, db: Db, settings: AppSettings) -> TrackerTestOut:
    """Send one short request with an endpoint, a deployment and an effort level that may not be
    saved yet (always 200: ok or why not)."""
    ok, message = llm_endpoints.try_model(db, settings, body, admin)
    db.commit()
    return TrackerTestOut(ok=ok, message=message)


@router.post("/models/{model_id}/test", response_model=TrackerTestOut)
def test_model(model_id: uuid.UUID, admin: Admin, db: Db, settings: AppSettings) -> TrackerTestOut:
    """The same for a model as it is saved. The Health page counts it."""
    model = llm_models.get_model(db, model_id)
    ok, message = llm_endpoints.test_model(db, settings, model, admin)
    db.commit()
    return TrackerTestOut(ok=ok, message=message)


# --- LLM endpoints: where the models are reached (F-64) ---------------------------------


def _endpoints_out(db: Session, rows: list[LlmEndpoint]) -> list[LlmEndpointOut]:
    users, states = llm_endpoints.models_by_endpoint(db), llm_endpoints.states(db, rows)
    found = []
    for row in rows:
        out = LlmEndpointOut.model_validate(row)
        out.models = [LlmModelRef.model_validate(m) for m in users.get(row.id, [])]
        if state := states.get(row.id):
            out.state = LlmEndpointState.model_validate(state)
        found.append(out)
    return found


@router.get("/llm-endpoints", response_model=list[LlmEndpointOut])
def list_llm_endpoints(_: Admin, db: Db) -> list[LlmEndpointOut]:
    return _endpoints_out(db, llm_endpoints.list_endpoints(db))


@router.post("/llm-endpoints", response_model=LlmEndpointOut, status_code=status.HTTP_201_CREATED)
def create_llm_endpoint(
    body: LlmEndpointCreate, admin: Admin, db: Db, settings: AppSettings
) -> LlmEndpointOut:
    row = llm_endpoints.create_endpoint(db, settings, body, admin)
    db.commit()
    return _endpoints_out(db, [row])[0]


@router.post("/llm-endpoints/test", response_model=TrackerTestOut)
def try_llm_endpoint(
    body: LlmEndpointTry, admin: Admin, db: Db, settings: AppSettings
) -> TrackerTestOut:
    """Send one short request to a deployment of an endpoint that may not be saved yet (always 200:
    ok or why not)."""
    ok, message = llm_endpoints.try_endpoint(db, settings, body, admin)
    db.commit()
    return TrackerTestOut(ok=ok, message=message)


@router.patch("/llm-endpoints/{endpoint_id}", response_model=LlmEndpointOut)
def update_llm_endpoint(
    endpoint_id: uuid.UUID, body: LlmEndpointUpdate, admin: Admin, db: Db, settings: AppSettings
) -> LlmEndpointOut:
    row = llm_endpoints.update_endpoint(db, settings, endpoint_id, body, admin)
    db.commit()
    db.refresh(row)
    return _endpoints_out(db, [row])[0]


@router.delete("/llm-endpoints/{endpoint_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_llm_endpoint(endpoint_id: uuid.UUID, admin: Admin, db: Db) -> None:
    llm_endpoints.delete_endpoint(db, endpoint_id, admin)
    db.commit()


@router.post("/llm-endpoints/{endpoint_id}/test", response_model=TrackerTestOut)
def test_llm_endpoint(
    endpoint_id: uuid.UUID, body: LlmEndpointTest, admin: Admin, db: Db, settings: AppSettings
) -> TrackerTestOut:
    """Send one short request to each model of the endpoint that people can pick, or to the
    deployment that is named (always 200)."""
    ok, message = llm_endpoints.test_endpoint(db, settings, endpoint_id, admin, body.deployment)
    db.commit()
    return TrackerTestOut(ok=ok, message=message)


# --- MCP keys (phase 8, F-28, F-59). What people do with their own ones: api/mcp_keys.py ---------


@router.get("/mcp-keys", response_model=list[McpKeyOut])
def list_mcp_keys(_: Admin, db: Db) -> list[McpKeyOut]:
    standing = mcp_keys.standings(db)
    return [_mcp_key_out(db, k, standing(k)) for k in mcp_keys.list_keys(db)]


def _mcp_key_out(db: Db, row: McpKey, now_is: mcp_keys.Standing) -> McpKeyOut:
    out = McpKeyOut.model_validate(row)
    out.state, out.works_until = now_is.state, now_is.works_until
    out.by_themselves = mcp_keys.made_by_its_person(row)
    if now_is.person is not None:
        out.person_id = now_is.person.id
        if row.person_id is not None:
            out.user_name = now_is.person.name  # it may have changed since
    else:
        out.opens_nothing = people.access_required(db)
    return out


@router.post("/mcp-keys", response_model=McpKeyCreated, status_code=status.HTTP_201_CREATED)
def create_mcp_key(body: McpKeyCreate, admin: Admin, db: Db) -> McpKeyCreated:
    """A new key for one person. The key is in this answer only: LUMINA keeps its hash."""
    row, key = mcp_keys.create_key(db, body.user_name, body.note, admin, body.person_id)
    db.commit()
    return McpKeyCreated(**_mcp_key_out(db, row, mcp_keys.standings(db)(row)).model_dump(), key=key)


@router.get("/mcp-keys/makers", response_model=McpKeyMakers)
def mcp_key_makers(_: Admin, db: Db) -> McpKeyMakers:
    return McpKeyMakers(makers=mcp_keys.makers(db))


@router.put("/mcp-keys/makers", response_model=McpKeyMakers)
def set_mcp_key_makers(body: McpKeyMakers, admin: Admin, db: Db) -> McpKeyMakers:
    mcp_keys.set_makers(db, body.makers, admin)
    db.commit()
    return McpKeyMakers(makers=mcp_keys.makers(db))


@router.post("/mcp-keys/{key_id}/revoke", response_model=McpKeyOut)
def revoke_mcp_key(key_id: uuid.UUID, admin: Admin, db: Db) -> McpKeyOut:
    row = mcp_keys.revoke_key(db, key_id, admin)
    db.commit()
    return _mcp_key_out(db, row, mcp_keys.standings(db)(row))


# --- Contact --------------------------------------------------------------------------


@router.put("/contact", response_model=Contact)
def set_contact(body: Contact, admin: Admin, db: Db) -> Contact:
    """What people see when they click *Contact*. Everyone reads it at ``GET /contact``."""
    saved = contact.save(db, body.model_dump(), admin)
    db.commit()
    return Contact.model_validate(saved)


# --- Audit log ------------------------------------------------------------------------


# --- Tool result sizes (phase 3) --------------------------------------------------------


@router.get("/harness", response_model=HarnessSettings)
def get_harness(_: Admin, db: Db) -> HarnessSettings:
    return HarnessSettings(**asdict(hconfig.get_harness(db)))


@router.put("/harness", response_model=HarnessSettings)
def put_harness(body: HarnessSettings, admin: Admin, db: Db) -> HarnessSettings:
    cfg = hconfig.save_harness(db, body.model_dump(), admin.actor, admin.role)
    return HarnessSettings(**asdict(cfg))


# -- the decision model for tool results ---------------------------------------------------
def _decision_project_out(s: decisions.ProjectStats) -> DecisionProjectOut:
    p = s.project
    return DecisionProjectOut(
        id=p.id,
        key=p.key,
        name=p.name,
        setting=p.decision_mode,
        mode=s.mode,
        paused=s.paused,
        checked=s.checked,
        nothing=s.nothing,
        unsure=s.unsure,
        failed=s.failed,
        measured=s.measured,
        wrong=s.wrong,
        hidden=s.hidden,
        opened=s.opened,
        saved_tokens=s.saved_tokens,
        cost=s.cost,
        cost_missing=s.cost_missing,
        blocker=s.blocker,
    )


def _decision_out(db: Db) -> DecisionOut:
    cfg = hconfig.get_decision(db)
    model = decision.model_of(db, cfg)
    return DecisionOut(
        **{**asdict(cfg), "model_id": model.id if model else None},
        model_name=model.name if model else None,
        all_tools=list(hconfig.CHECKABLE_TOOLS),
        needed=decisions.NEEDED,
        projects=[_decision_project_out(s) for s in decisions.stats(db)],
    )


@router.get("/decision-model", response_model=DecisionOut)
def get_decision_model(_: Admin, db: Db) -> DecisionOut:
    return _decision_out(db)


@router.put("/decision-model", response_model=DecisionOut)
def put_decision_model(body: DecisionSettings, admin: Admin, db: Db) -> DecisionOut:
    if body.model_id is not None:
        llm_models.get_model(db, body.model_id)
    values = body.model_dump(mode="json")
    hconfig.save_decision(db, values, admin.actor, admin.role)
    return _decision_out(db)


@router.put("/decision-model/projects/{project_id}", response_model=DecisionProjectOut)
def put_decision_project(
    project_id: uuid.UUID, body: DecisionProjectIn, admin: Admin, db: Db
) -> DecisionProjectOut:
    row = decisions.set_mode(db, project_id, body.mode, body.reason, admin)
    db.commit()
    return _decision_project_out(row)


@router.get("/decision-model/checks", response_model=OutputCheckPage)
def list_decision_checks(
    _: Admin,
    db: Db,
    project_id: uuid.UUID | None = None,
    show: str = "nothing",
    before_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> OutputCheckPage:
    rows, more = decisions.checks(
        db, project_id=project_id, show=show, before_id=before_id, limit=limit
    )
    return OutputCheckPage(
        checks=[
            OutputCheckOut(
                id=c.id,
                investigation_id=inv.id,
                project_key=key,
                ticket_key=inv.ticket_key,
                title=inv.title,
                call_number=c.call_number,
                tool=c.tool,
                args=c.args,
                agent=c.agent_name,
                model_name=c.model_name,
                mode=c.mode,
                answer=c.answer,
                reason=c.reason,
                noticed=c.noticed,
                hidden=c.hidden,
                opened=c.opened_at is not None,
                wrong=c.wrong,
                wrong_refs=c.wrong_refs,
                saved_tokens=c.saved_tokens,
                ms=c.duration_ms,
                created_at=c.created_at,
            )
            for c, inv, key in rows
        ],
        more=more,
    )


@router.get("/home", response_model=AdminHome)
def get_home(_: Admin, db: Db, settings: AppSettings) -> AdminHome:
    """What needs a LUMINA Admin now, and what each project has and is used for."""
    return AdminHome.model_validate(admin_home.home(db, settings))


@router.get("/audit", response_model=AuditPage)
def audit_log(
    _: Admin,
    db: Db,
    entity: Annotated[str | None, Query(description="One or more kinds, with commas.")] = None,
    project_id: Annotated[uuid.UUID | None, Query(description="Only of this project.")] = None,
    action: str | None = None,
    actor: str | None = None,
    before_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> AuditPage:
    query = select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit + 1)
    if entity:
        query = query.where(AuditEvent.entity.in_(entity.split(",")))
    if project_id is not None:
        query = query.where(admin_home.changes_of(projects.get_project(db, project_id)))
    if action:
        query = query.where(AuditEvent.action.startswith(action))
    if actor:
        pattern = actor.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.where(AuditEvent.actor.ilike(f"%{pattern}%", escape="\\"))
    if before_id is not None:
        query = query.where(AuditEvent.id < before_id)
    rows = list(db.scalars(query))
    more = len(rows) > limit
    rows = rows[:limit]
    return AuditPage(
        events=[AuditEventOut.model_validate(r) for r in rows],
        next_before_id=rows[-1].id if more and rows else None,
    )
