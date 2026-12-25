"""Routes for freeing the disk: the LUMINA Admin's Storage page (bulk delete), and deleting one
investigation from its own page. What is deleted, and what stays: services/deletion.py."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from lumina.identity import Admin, AppSettings, Db, OptionalAdmin, User
from lumina.models import Investigation, StoredFile
from lumina.schemas import (
    DeleteIn,
    DeleteMode,
    DeletePlan,
    DeletePlanIn,
    DeleteResult,
    DeleteSkipped,
    StorageInvestigation,
    StorageOut,
    StoragePage,
)
from lumina.services import deletion, investigations

router = APIRouter(prefix="/api/v1", tags=["storage"])


def _result(out: deletion.Outcome) -> DeleteResult:
    return DeleteResult(
        investigations=out.investigations,
        runs=out.runs,
        test_runs=out.test_runs,
        freed_bytes=out.all_bytes,
        skipped=[DeleteSkipped.model_validate(s) for s in out.skipped],
    )


# --- One investigation, from its page --------------------------------------------------------


@router.get("/investigations/{investigation_id}/delete-plan", response_model=DeletePlan)
def delete_plan(
    investigation_id: uuid.UUID, db: Db, settings: AppSettings, only_run: bool = False
) -> DeletePlan:
    """How much each kind of delete would free. Changes nothing."""
    inv = investigations.get_investigation(db, investigation_id)
    return DeletePlan.model_validate(deletion.plan(db, settings, [inv.id], only_run))


@router.delete("/investigations/{investigation_id}", response_model=DeleteResult)
def delete_investigation(
    investigation_id: uuid.UUID,
    mode: DeleteMode,
    user: User,
    admin: OptionalAdmin,
    db: Db,
    settings: AppSettings,
    only_run: bool = False,
) -> DeleteResult:
    """Delete it for good: its log files only, or everything. For who started it, and the
    LUMINA Admin. All its runs go, or with ``only_run`` just this one."""
    inv = investigations.get_investigation(db, investigation_id)
    deletion.check_may_delete(db, inv, user, admin is not None, only_run)
    by, role = (admin.actor, admin.role) if admin is not None else (user.name, "user")
    out = deletion.delete_one(db, settings, inv.id, mode, by=by, role=role, only_run=only_run)
    return _result(out)


# --- LUMINA Admin: Storage ---------------------------------------------------------------------


@router.get("/admin/storage", response_model=StorageOut)
def storage(_: Admin, db: Db, settings: AppSettings) -> StorageOut:
    disk = deletion.disk(settings)
    unused = deletion.unused(db, settings)
    count, size = db.execute(
        select(func.count(), func.coalesce(func.sum(StoredFile.size), 0)).select_from(StoredFile)
    ).one()
    with_files = select(func.count()).where(Investigation.files_deleted_at.is_(None))
    return StorageOut(
        disk_total=disk.total,
        disk_free=disk.free,
        stored_files=count,
        stored_bytes=int(size),
        unused_files=unused.count,
        unused_bytes=unused.bytes,
        investigations=db.scalar(with_files.select_from(Investigation)) or 0,
    )


@router.delete("/admin/storage/unused", response_model=DeleteResult)
def delete_unused(admin: Admin, db: Db, settings: AppSettings) -> DeleteResult:
    """Delete downloads and uploads that no investigation uses."""
    _, freed = deletion.delete_unused(db, settings, by=admin.actor, role=admin.role)
    return DeleteResult(investigations=0, test_runs=0, freed_bytes=freed)


@router.get("/admin/storage/investigations", response_model=StoragePage)
def storage_investigations(
    _: Admin,
    db: Db,
    settings: AppSettings,
    project_id: uuid.UUID | None = None,
    q: str = "",
    older_than_days: Annotated[int | None, Query(ge=1, le=3650)] = None,
    kept: Literal["with_files", "files_deleted", "any"] = "with_files",
    sort: Literal["oldest", "largest"] = "oldest",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> StoragePage:
    rows, ids = deletion.search(
        db,
        settings,
        deletion.Filters(project_id, q[:200], older_than_days, kept, sort),
        limit,
        offset,
    )
    return StoragePage(
        ids=ids,
        items=[
            StorageInvestigation(
                id=r.investigation.id,
                project_key=r.investigation.project.key,
                project_name=r.investigation.project.name,
                project_deleted=r.investigation.project.deleted_at is not None,
                ticket_key=r.investigation.ticket_key,
                title=r.investigation.title,
                started_by=r.investigation.started_by,
                created_at=r.investigation.created_at,
                last_activity=r.last_activity,
                status=r.investigation.status,
                report_version=r.investigation.report_version,
                root_cause_label=r.investigation.root_cause_label,
                runs=r.runs,
                test_runs=r.test_runs,
                bytes=r.bytes,
                files_deleted_at=r.investigation.files_deleted_at,
                files_deleted_by=r.investigation.files_deleted_by,
            )
            for r in rows
        ],
    )


@router.post("/admin/storage/investigations/plan", response_model=DeletePlan)
def plan_bulk_delete(body: DeletePlanIn, _: Admin, db: Db, settings: AppSettings) -> DeletePlan:
    return DeletePlan.model_validate(deletion.plan(db, settings, body.ids))


@router.post("/admin/storage/investigations/delete", response_model=DeleteResult)
def bulk_delete(body: DeleteIn, admin: Admin, db: Db, settings: AppSettings) -> DeleteResult:
    """Delete these investigations. The page sends a long selection in pieces, so it can show
    how far it is. What can't be deleted is skipped, with the reason."""
    return _result(
        deletion.delete_many(db, settings, body.ids, body.mode, by=admin.actor, role=admin.role)
    )
