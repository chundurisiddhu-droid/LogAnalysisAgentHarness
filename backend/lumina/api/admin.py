"""LUMINA Admin routes. All but status and sign-in need an admin token."""

import threading
import time
import uuid
from collections import deque
from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select

from lumina import admin_auth, audit
from lumina.errors import LuminaError
from lumina.files.rules import FileRules
from lumina.harness import config as hconfig
from lumina.harness import decision, llm
from lumina.identity import Admin, AppSettings, Db, OpenDb, PasswordCaller
from lumina.mcp import keys as mcp_keys
from lumina.models import AdminRole, AuditEvent, McpKey, Project, TrackerConnection
from lumina.schemas import (
    AdminPasswordChange,
    AdminSessionOut,
    AdminSignIn,
    AdminStatus,
    AuditEventOut,
    AuditPage,
    DecisionOut,
    DecisionProjectIn,
    DecisionProjectOut,
    DecisionSettings,
    FileRulesIn,
    FileRulesOut,
    HarnessSettings,
    LlmModelCreate,
    LlmModelOut,
    LlmModelUpdate,
    McpKeyCreate,
    McpKeyCreated,
    McpKeyOut,
    OutputCheckOut,
    OutputCheckPage,
    ProjectAdminOut,
    ProjectCreate,
    ProjectLock,
    ProjectUpdate,
    ProxyIn,
    ProxyOut,
    ProxyTestIn,
    TrackerConnectionIn,
    TrackerConnectionOut,
    TrackerTestOut,
)
from lumina.services import decisions, llm_models, people, projects, trackers

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])
# Not behind identity.caller: the LUMINA Admin password must work without a company sign-in.
open_router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


class _SignInThrottle:
    """Slows down password guessing: at most 10 failed sign-ins in 15 minutes."""

    def __init__(self, limit: int = 10, window_s: float = 900) -> None:
        self.limit, self.window_s = limit, window_s
        self._failures: deque[float] = deque()
        self._lock = threading.Lock()

    def _trim(self, now: float) -> None:
        while self._failures and now - self._failures[0] > self.window_s:
            self._failures.popleft()

    def retry_after(self) -> int:
        with self._lock:
            now = time.monotonic()
            self._trim(now)
            if len(self._failures) < self.limit:
                return 0
            return int(self.window_s - (now - self._failures[0])) + 1

    def failed(self) -> None:
        with self._lock:
            self._failures.append(time.monotonic())

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()


sign_in_throttle = _SignInThrottle()


# --- Sign-in --------------------------------------------------------------------------


@open_router.get("/status", response_model=AdminStatus)
def admin_status(db: OpenDb) -> AdminStatus:
    return AdminStatus(password_set=admin_auth.password_is_set(db))


@open_router.post("/sign-in", response_model=AdminSessionOut)
def password_sign_in(
    body: AdminSignIn, who: PasswordCaller, db: OpenDb, settings: AppSettings
) -> AdminSessionOut:
    people.set_caller(db, who)
    user = who.name
    wait = sign_in_throttle.retry_after()
    if wait:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Too many wrong passwords. Try again in {max(1, wait // 60)} minutes.",
            headers={"Retry-After": str(wait)},
        )
    if not admin_auth.password_is_set(db):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "No LUMINA Admin password is set yet. Set one on the server with "
            "`lumina set-admin-password`.",
        )
    if not admin_auth.check_password(db, body.password):
        sign_in_throttle.failed()
        audit.record(
            db,
            actor=user,
            actor_role="user",
            action="admin.sign_in_failed",
            entity="admin",
            entity_id=AdminRole.lumina_admin,
            summary="Wrong LUMINA Admin password",
        )
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "That password is not right.")
    token, session = admin_auth.sign_in(
        db, body.password, actor=user, hours=settings.admin_session_hours
    )
    db.commit()
    return AdminSessionOut(
        token=token, role=session.role, actor=session.actor_name, expires_at=session.expires_at
    )


@router.get("/session", response_model=AdminSessionOut)
def current_session(admin: Admin) -> AdminSessionOut:
    return AdminSessionOut(
        role=admin.role,
        actor=admin.actor,
        expires_at=admin.expires_at,
        by_password=admin.by_password,
    )


@router.post("/sign-out", status_code=status.HTTP_204_NO_CONTENT)
def sign_out(admin: Admin, db: Db) -> None:
    if admin.by_password:
        admin_auth.sign_out(db, admin.session_id, actor=admin.actor)
        db.commit()


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(body: AdminPasswordChange, admin: Admin, db: Db) -> None:
    """Change the password. Every admin sign-in ends, this one too."""
    if not admin_auth.check_password(db, body.current_password):
        # 403, not 401: the admin stays signed in after mistyping the current password.
        raise HTTPException(status.HTTP_403_FORBIDDEN, "The current password is not right.")
    try:
        admin_auth.set_password(db, body.new_password, actor=admin.actor)
    except admin_auth.PasswordTooShort as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    db.commit()


# --- Projects -------------------------------------------------------------------------


def _project_out(db: Db, project: Project) -> ProjectAdminOut:
    out = ProjectAdminOut.model_validate(project)
    out.graph_password_set = project.graph_password_hash is not None
    out.admin_password_set = project.admin_password_hash is not None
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


# --- Tracker connection and file rules -------------------------------------------------


def _tracker_out(project: Project, conn: TrackerConnection | None) -> TrackerConnectionOut:
    allowed = list(trackers.AUTH_TYPES[project.tracker_type])
    if conn is None:
        return TrackerConnectionOut(
            configured=False,
            tracker_type=project.tracker_type,
            auth_types=allowed,
            auth_type=allowed[0],
            api_version="3" if project.tracker_type == "jira" else "",
        )
    snap = trackers.snapshot(conn) or {}
    return TrackerConnectionOut(
        configured=True,
        tracker_type=project.tracker_type,
        auth_types=allowed,
        updated_by=conn.updated_by,
        updated_at=conn.updated_at,
        **snap,
    )


@router.get("/projects/{project_id}/tracker", response_model=TrackerConnectionOut)
def get_tracker(project_id: uuid.UUID, _: Admin, db: Db) -> TrackerConnectionOut:
    project = projects.get_project(db, project_id)
    return _tracker_out(project, trackers.get_connection(db, project))


@router.put("/projects/{project_id}/tracker", response_model=TrackerConnectionOut)
def put_tracker(
    project_id: uuid.UUID,
    body: TrackerConnectionIn,
    admin: Admin,
    db: Db,
    settings: AppSettings,
) -> TrackerConnectionOut:
    project = projects.get_project(db, project_id)
    values = body.model_dump(exclude={"secret", "clear_secret"})
    conn = trackers.save_connection(
        db,
        settings,
        project,
        values,
        body.secret,
        body.clear_secret,
        actor=admin.actor,
        role=admin.role,
    )
    db.commit()
    db.refresh(conn)
    return _tracker_out(project, conn)


@router.post("/projects/{project_id}/tracker/test", response_model=TrackerTestOut)
def test_tracker(
    project_id: uuid.UUID, admin: Admin, db: Db, settings: AppSettings
) -> TrackerTestOut:
    project = projects.get_project(db, project_id)
    try:
        message = trackers.test_connection(db, settings, project)
        ok = True
    except LuminaError as exc:
        message, ok = exc.message, False
    audit.record(
        db,
        actor=admin.actor,
        actor_role=admin.role,
        action="tracker.test",
        entity="project",
        entity_id=str(project.id),
        summary=f"Tracker test for {project.key}: {'ok' if ok else 'failed'}",
        after={"ok": ok, "message": message},
    )
    db.commit()
    return TrackerTestOut(ok=ok, message=message)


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


# --- MCP keys (phase 8, F-28) -----------------------------------------------------------


@router.get("/mcp-keys", response_model=list[McpKeyOut])
def list_mcp_keys(_: Admin, db: Db) -> list[McpKeyOut]:
    standing = mcp_keys.standings(db)
    return [_mcp_key_out(k, standing(k)) for k in mcp_keys.list_keys(db)]


def _mcp_key_out(row: McpKey, now_is: mcp_keys.Standing) -> McpKeyOut:
    out = McpKeyOut.model_validate(row)
    out.state, out.works_until = now_is.state, now_is.works_until
    if now_is.person is not None:
        out.person_id = now_is.person.id
        if row.person_id is not None:
            out.user_name = now_is.person.name  # it may have changed since
    return out


@router.post("/mcp-keys", response_model=McpKeyCreated, status_code=status.HTTP_201_CREATED)
def create_mcp_key(body: McpKeyCreate, admin: Admin, db: Db) -> McpKeyCreated:
    """A new key for one person. The key is in this answer only: LUMINA keeps its hash."""
    row, key = mcp_keys.create_key(db, body.user_name, body.note, admin, body.person_id)
    db.commit()
    return McpKeyCreated(**_mcp_key_out(row, mcp_keys.standings(db)(row)).model_dump(), key=key)


@router.post("/mcp-keys/{key_id}/revoke", response_model=McpKeyOut)
def revoke_mcp_key(key_id: uuid.UUID, admin: Admin, db: Db) -> McpKeyOut:
    row = mcp_keys.revoke_key(db, key_id, admin)
    db.commit()
    return _mcp_key_out(row, mcp_keys.standings(db)(row))


# --- Audit log ------------------------------------------------------------------------


# --- LLM proxy and tool result sizes (phase 3) -----------------------------------------


def _proxy_out(cfg: hconfig.ProxyConfig) -> ProxyOut:
    return ProxyOut(**cfg.public())


@router.get("/llm-proxy", response_model=ProxyOut)
def get_proxy(_: Admin, db: Db) -> ProxyOut:
    return _proxy_out(hconfig.get_proxy(db))


@router.put("/llm-proxy", response_model=ProxyOut)
def put_proxy(body: ProxyIn, admin: Admin, db: Db, settings: AppSettings) -> ProxyOut:
    values = body.model_dump(exclude={"key", "clear_key"})
    cfg = hconfig.save_proxy(
        db, settings, values, body.key, body.clear_key, admin.actor, admin.role
    )
    return _proxy_out(cfg)


@router.post("/llm-proxy/test", response_model=TrackerTestOut)
def test_proxy(body: ProxyTestIn, admin: Admin, db: Db, settings: AppSettings) -> TrackerTestOut:
    """Send one tiny request to a model through the proxy (always 200: ok or why not)."""
    model = llm_models.get_model(db, body.model_id)
    cfg = hconfig.get_proxy(db)
    key = hconfig.proxy_key(settings, cfg) if cfg.key_encrypted else None
    result = llm.test_model(model, cfg, key)
    audit.record(
        db,
        actor=admin.actor,
        actor_role=admin.role,
        action="llm_proxy.test",
        entity="model",
        entity_id=str(model.id),
        summary=f"Tested {model.name}: {'ok' if result['ok'] else 'failed'}",
        after={"ok": result["ok"], "message": result["message"]},
    )
    db.commit()
    return TrackerTestOut(**result)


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


@router.get("/audit", response_model=AuditPage)
def audit_log(
    _: Admin,
    db: Db,
    entity: str | None = None,
    action: str | None = None,
    actor: str | None = None,
    before_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> AuditPage:
    query = select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit + 1)
    if entity:
        query = query.where(AuditEvent.entity == entity)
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
