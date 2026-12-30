"""Agent setup (phase 6): the global bundle and one per project, their drafts and versions,
publishing and rolling back, diffs, script approvals, test runs, and what a turn gets.

Edits go into the bundle's draft; publishing makes the next version (v1, v2...) live. A
turn always uses the live versions (a test run uses the copy it was started with) and
records which ones (``Turn.config_versions``).
"""

import difflib
import shutil
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from lumina import audit
from lumina.agentsetup import bundle as bb
from lumina.agentsetup import items
from lumina.config import Settings
from lumina.errors import Conflict, Forbidden, Invalid, NotFound
from lumina.files import archives
from lumina.models import (
    AdminRole,
    AgentConfig,
    AgentConfigVersion,
    Investigation,
    InvestigationFile,
    InvestigationStatus,
    LlmModel,
    Project,
    ScriptApproval,
    TurnKind,
)
from lumina.services import people

GLOBAL = "global"
MAX_DIFF_CHARS = 200_000


# -- bundles -------------------------------------------------------------------------------
def scope_of(project: Project | None) -> str:
    return GLOBAL if project is None else str(project.id)


def get_config(db: Session, project: Project | None) -> AgentConfig:
    """The bundle of the project (or the global one), made on first use."""
    scope = scope_of(project)
    cfg = db.scalar(select(AgentConfig).where(AgentConfig.scope == scope))
    if cfg is not None:
        return cfg
    try:
        with db.begin_nested():
            cfg = AgentConfig(scope=scope, project_id=project.id if project else None)
            db.add(cfg)
    except IntegrityError:  # made at the same moment by another request
        cfg = db.scalar(select(AgentConfig).where(AgentConfig.scope == scope))
        assert cfg is not None
    return cfg


def find_config(db: Session, project_id: uuid.UUID | None) -> AgentConfig | None:
    scope = GLOBAL if project_id is None else str(project_id)
    return db.scalar(select(AgentConfig).where(AgentConfig.scope == scope))


def versions(db: Session, cfg: AgentConfig) -> list[AgentConfigVersion]:
    return list(
        db.scalars(
            select(AgentConfigVersion)
            .where(AgentConfigVersion.config_id == cfg.id, AgentConfigVersion.kind == "published")
            .order_by(AgentConfigVersion.number.desc())
        )
    )


def get_version(db: Session, cfg: AgentConfig, number: int) -> AgentConfigVersion:
    v = db.scalar(
        select(AgentConfigVersion).where(
            AgentConfigVersion.config_id == cfg.id, AgentConfigVersion.number == number
        )
    )
    if v is None:
        raise NotFound(f"There is no version v{number}.")
    return v


def live_files(db: Session, cfg: AgentConfig) -> dict[str, str]:
    if cfg.live_number is None:
        return {}
    return dict(get_version(db, cfg, cfg.live_number).files or {})


def draft_files(db: Session, cfg: AgentConfig) -> dict[str, str]:
    """The draft, or the live files when there is no draft."""
    return dict(cfg.draft) if cfg.draft is not None else live_files(db, cfg)


def files_of(db: Session, cfg: AgentConfig, which: str) -> dict[str, str]:
    """``draft``, ``live`` or a version number (``3`` or ``v3``)."""
    if which == "draft":
        return draft_files(db, cfg)
    if which == "live":
        return live_files(db, cfg)
    try:
        number = int(which.lstrip("v"))
    except ValueError:
        raise Invalid("Pick the draft, live or a version number.") from None
    return dict(get_version(db, cfg, number).files or {})


def check_context(db: Session, cfg: AgentConfig, tools: frozenset[str]) -> bb.CheckContext:
    """What a bundle's headers may name: LUMINA's tools, the enabled models, and for a
    project the live global skills and scripts."""
    models = frozenset(db.scalars(select(LlmModel.name).where(LlmModel.enabled.is_(True))))
    other_skills: frozenset[str] = frozenset()
    other_scripts: frozenset[str] = frozenset()
    if cfg.scope != GLOBAL:
        glob = find_config(db, None)
        if glob is not None:
            parsed = bb.parse(live_files(db, glob))
            other_skills, other_scripts = frozenset(parsed.skills), frozenset(parsed.scripts)
    return bb.CheckContext(
        tools=tools, models=models, other_skills=other_skills, other_scripts=other_scripts
    )


# -- who may edit --------------------------------------------------------------------------
def require_editor(cfg: AgentConfig, role: str, project_id: str | None) -> None:
    if role == AdminRole.lumina_admin:
        return
    if (
        role == AdminRole.project_admin
        and cfg.scope != GLOBAL
        and project_id is not None
        and str(cfg.project_id) == project_id
    ):
        return
    raise Forbidden("Only the LUMINA Admin or this project's Project Admin can change this.")


def _where(project: Project | None) -> str:
    return "for all projects" if project is None else f"for {project.key}"


# -- the draft -----------------------------------------------------------------------------
def _save_draft(
    db: Session,
    cfg: AgentConfig,
    files: dict[str, str],
    actor: str,
    role: str,
    changed: list[str],
) -> None:
    bb.check_sizes(files)
    if cfg.draft is None:
        cfg.draft_base = cfg.live_number
    cfg.draft = files
    cfg.draft_by = actor
    cfg.draft_at = datetime.now(UTC)
    for path in changed:
        if bb.is_python(path) and path in files:
            request_approval(db, cfg, path, files[path], actor, role)


def put_file(
    db: Session,
    cfg: AgentConfig,
    project: Project | None,
    path: str,
    text: str,
    *,
    actor: str,
    role: str,
) -> str:
    path = bb.clean_path(path)
    text = bb.decode_text(text.encode("utf-8"), path)
    files = draft_files(db, cfg)
    is_new = path not in files
    if not is_new and files[path] == text and cfg.draft is not None:
        return path
    files[path] = text
    _save_draft(db, cfg, files, actor, role, [path])
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="agent_setup.file_saved",
        entity="agent_setup",
        entity_id=cfg.scope,
        summary=f"{'Added' if is_new else 'Changed'} {path}, {_where(project)}, not live yet",
        after={"path": path, "bytes": len(text.encode("utf-8")), "sha256": bb.sha256(text)},
    )
    return path


def put_files(
    db: Session,
    cfg: AgentConfig,
    project: Project | None,
    new: dict[str, str],
    *,
    actor: str,
    role: str,
) -> list[str]:
    """Add or replace several files (an upload)."""
    files = draft_files(db, cfg)
    changed = [p for p, t in new.items() if files.get(p) != t]
    files.update(new)
    _save_draft(db, cfg, files, actor, role, changed)
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="agent_setup.uploaded",
        entity="agent_setup",
        entity_id=cfg.scope,
        summary=f"Uploaded {len(new)} files, {_where(project)}, not live yet",
        after={"paths": sorted(new)[:200], "changed": len(changed)},
    )
    return sorted(new)


def delete_path(
    db: Session,
    cfg: AgentConfig,
    project: Project | None,
    path: str,
    *,
    actor: str,
    role: str,
) -> list[str]:
    """Delete a file, or every file under a folder (``skills/x/``)."""
    folder = path.endswith("/")
    target = path.replace("\\", "/").strip().strip("/")
    files = draft_files(db, cfg)
    gone = [p for p in files if p == target or (folder and p.startswith(target + "/"))]
    if not gone:
        raise NotFound(f"There is no {path} in the draft.")
    for p in gone:
        del files[p]
    _save_draft(db, cfg, files, actor, role, [])
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="agent_setup.deleted",
        entity="agent_setup",
        entity_id=cfg.scope,
        summary=f"Deleted {path}, {_where(project)}, not live yet",
        before={"paths": gone[:200]},
    )
    return gone


def discard_draft(
    db: Session, cfg: AgentConfig, project: Project | None, *, actor: str, role: str
) -> None:
    if cfg.draft is None:
        return
    _clear_draft(cfg)
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="agent_setup.draft_discarded",
        entity="agent_setup",
        entity_id=cfg.scope,
        summary=f"Threw away the changes that were not live, {_where(project)}",
    )


def restore_into_draft(
    db: Session,
    cfg: AgentConfig,
    project: Project | None,
    number: int,
    *,
    actor: str,
    role: str,
) -> None:
    """Start the draft from an older version (to change it before publishing)."""
    files = dict(get_version(db, cfg, number).files or {})
    _save_draft(db, cfg, files, actor, role, [])
    cfg.draft_base = cfg.live_number
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="agent_setup.draft_from_version",
        entity="agent_setup",
        entity_id=cfg.scope,
        summary=f"Took version {number} to change it, {_where(project)}, not live yet",
    )


# -- versions ------------------------------------------------------------------------------
def changes(old: dict[str, str], new: dict[str, str]) -> dict[str, list[str]]:
    return {
        "added": sorted(set(new) - set(old)),
        "removed": sorted(set(old) - set(new)),
        "changed": sorted(p for p in set(old) & set(new) if old[p] != new[p]),
    }


def publish(
    db: Session,
    cfg: AgentConfig,
    project: Project | None,
    note: str,
    ctx: bb.CheckContext,
    *,
    actor: str,
    role: str,
) -> AgentConfigVersion:
    """Make the whole draft live."""
    if cfg.draft is None:
        raise Conflict("There is no draft to publish. Change a file first.")
    files = dict(cfg.draft)
    version = _new_version(db, cfg, project, files, note, ctx, actor=actor, role=role)
    _clear_draft(cfg)
    return version


def _clear_draft(cfg: AgentConfig) -> None:
    cfg.draft = None
    cfg.draft_base = None
    cfg.draft_by = ""
    cfg.draft_at = None


def _new_version(
    db: Session,
    cfg: AgentConfig,
    project: Project | None,
    files: dict[str, str],
    note: str,
    ctx: bb.CheckContext,
    *,
    actor: str,
    role: str,
) -> AgentConfigVersion:
    """Check the files and make them the next live version."""
    old = live_files(db, cfg)
    if files == old and cfg.live_number is not None:
        raise Conflict("The draft is the same as the live version.")
    parsed = bb.parse(files, ctx)
    if parsed.errors:
        first = "; ".join(f"{p.path}: {p.message}" for p in parsed.errors[:3])
        more = f" (and {len(parsed.errors) - 3} more)" if len(parsed.errors) > 3 else ""
        raise Invalid(f"Fix these first: {first}{more}.")
    number = (
        db.scalar(
            select(func.max(AgentConfigVersion.number)).where(
                AgentConfigVersion.config_id == cfg.id
            )
        )
        or 0
    ) + 1
    version = AgentConfigVersion(
        config_id=cfg.id,
        number=number,
        kind="published",
        files=files,
        note=note.strip()[:2000],
        created_by=actor,
        created_role=role,
    )
    db.add(version)
    before = cfg.live_number
    cfg.live_number = number
    if cfg.off:  # a skill that is gone and comes back later is on
        cfg.off = [n for n in cfg.off if items.main_of(items.SKILL, n) in files]
    for path, text in files.items():
        if bb.is_python(path):
            request_approval(db, cfg, path, text, actor, AdminRole.project_admin)
    diff = changes(old, files)
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="agent_setup.published",
        entity="agent_setup",
        entity_id=cfg.scope,
        summary=f"Made version {number} of the skills and instructions live, {_where(project)}"
        + (f": {note.strip()[:120]}" if note.strip() else ""),
        before={"live": before},
        after={"live": number, **{k: v[:100] for k, v in diff.items()}},
    )
    db.flush()
    return version


# -- one skill, document, sub-agent, script, or the instructions ---------------------------
def save_item(
    db: Session,
    cfg: AgentConfig,
    project: Project | None,
    spec: items.Spec,
    ctx: bb.CheckContext,
    *,
    live: bool,
    actor: str,
    role: str,
) -> None:
    """Add or change one thing the agent knows. ``live`` makes only this one live: what else
    waits in the draft goes on waiting."""
    kind, name = spec.kind, items.check_name(spec.kind, spec.name)
    draft, now = draft_files(db, cfg), live_files(db, cfg)
    new = items.build(spec, draft)
    known = bool(items.paths_of(draft, kind, name))

    def same(files: dict[str, str]) -> bool:
        return new == {p: files[p] for p in items.paths_of(files, kind, name)}

    if same(draft) and (not live or same(now)):
        return
    done = "Deleted" if not new else "Changed" if known else "Added"
    what = f"{done} {_item(kind, name)}"
    _put_item(db, cfg, project, kind, name, new, what, ctx, live=live, actor=actor, role=role)


def delete_item(
    db: Session,
    cfg: AgentConfig,
    project: Project | None,
    kind: str,
    name: str,
    ctx: bb.CheckContext,
    *,
    live: bool,
    actor: str,
    role: str,
) -> None:
    if not items.paths_of({**live_files(db, cfg), **draft_files(db, cfg)}, kind, name):
        raise NotFound(f"There is no {items.WORDS[kind]} {name} here.")
    what = f"Deleted {_item(kind, name)}"
    _put_item(db, cfg, project, kind, name, {}, what, ctx, live=live, actor=actor, role=role)


def _item(kind: str, name: str) -> str:
    return f"the {items.WORDS[kind]} {name}".rstrip()


def _put_item(
    db: Session,
    cfg: AgentConfig,
    project: Project | None,
    kind: str,
    name: str,
    new: dict[str, str],
    what: str,
    ctx: bb.CheckContext,
    *,
    live: bool,
    actor: str,
    role: str,
) -> None:
    def put(files: dict[str, str]) -> dict[str, str]:
        gone = set(items.paths_of(files, kind, name))
        return {p: t for p, t in files.items() if p not in gone} | new

    draft, now = draft_files(db, cfg), live_files(db, cfg)
    base = cfg.draft_base if cfg.draft is not None else cfg.live_number
    changed = [p for p, t in new.items() if draft.get(p) != t]
    # The draft first, so that a script of a LUMINA Admin counts as read by them.
    _save_draft(db, cfg, put(draft), actor, role, changed)
    cfg.draft_base = base
    if live and put(now) != now:
        version = _new_version(db, cfg, project, put(now), what, ctx, actor=actor, role=role)
        cfg.draft_base = version.number
    else:
        audit.record(
            db,
            actor=actor,
            actor_role=role,
            action="agent_setup.item_deleted" if not new else "agent_setup.item_saved",
            entity="agent_setup",
            entity_id=cfg.scope,
            summary=f"{what}, {_where(project)}" + ("" if live else ", not live yet"),
            after={"kind": kind, "name": name, "paths": sorted(new)[:200]},
        )
    if cfg.draft == live_files(db, cfg) and cfg.live_number is not None:
        _clear_draft(cfg)


def save_files(
    db: Session,
    cfg: AgentConfig,
    project: Project | None,
    new: dict[str, str],
    ctx: bb.CheckContext,
    *,
    live: bool,
    actor: str,
    role: str,
) -> None:
    """Several things at once, from one zip. ``live`` makes only these live."""
    new = {bb.clean_path(p): bb.decode_text(t.encode(), p) for p, t in new.items()}
    if not new:
        raise Invalid("There are no files to add.")
    now = live_files(db, cfg)
    put_files(db, cfg, project, new, actor=actor, role=role)
    if live and {**now, **new} != now:
        kinds = sorted({items.item_of(p) for p in new})
        said = ", ".join(_item(*k) for k in kinds[:4])
        more = f" and {len(kinds) - 4} more" if len(kinds) > 4 else ""
        version = _new_version(
            db, cfg, project, {**now, **new}, f"Added {said}{more}", ctx, actor=actor, role=role
        )
        cfg.draft_base = version.number
    if cfg.draft == live_files(db, cfg) and cfg.live_number is not None:
        _clear_draft(cfg)


def make_live(
    db: Session,
    cfg: AgentConfig,
    project: Project | None,
    number: int,
    *,
    actor: str,
    role: str,
) -> AgentConfigVersion:
    """Make an older (or newer) published version live again: a rollback."""
    version = get_version(db, cfg, number)
    if cfg.live_number == number:
        raise Conflict(f"v{number} is already live.")
    before = cfg.live_number
    cfg.live_number = number
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="agent_setup.made_live",
        entity="agent_setup",
        entity_id=cfg.scope,
        summary=f"Went back to version {number} of the skills and instructions, {_where(project)} "
        f"(was {before})",
        before={"live": before},
        after={"live": number},
    )
    return version


def diff(old: dict[str, str], new: dict[str, str]) -> list[dict[str, Any]]:
    """Per changed file: added, removed or changed, and a unified diff."""
    out: list[dict[str, Any]] = []
    budget = MAX_DIFF_CHARS
    for path in sorted(set(old) | set(new)):
        a, b = old.get(path), new.get(path)
        if a == b:
            continue
        status = "added" if a is None else "removed" if b is None else "changed"
        text = "".join(
            difflib.unified_diff(
                (a or "").splitlines(keepends=True),
                (b or "").splitlines(keepends=True),
                fromfile=f"a/{path}",
                tofile=f"b/{path}",
                n=3,
            )
        )
        cut = len(text) > budget
        out.append({"path": path, "status": status, "diff": text[: max(budget, 0)], "cut": cut})
        budget -= len(text)
    return out


# -- script approvals (F-23) ---------------------------------------------------------------
def request_approval(
    db: Session, cfg: AgentConfig, path: str, text: str, actor: str, role: str
) -> ScriptApproval:
    """The approval row for this exact content. A script the LUMINA Admin saves is
    approved by that save; anyone else's waits for the LUMINA Admin."""
    sha = bb.sha256(text)
    row = db.scalar(
        select(ScriptApproval).where(
            ScriptApproval.config_id == cfg.id,
            ScriptApproval.path == path,
            ScriptApproval.sha256 == sha,
        )
    )
    if row is not None:
        return row
    now = datetime.now(UTC)
    by_admin = role == AdminRole.lumina_admin
    row = ScriptApproval(
        config_id=cfg.id,
        path=path,
        sha256=sha,
        content=text,
        status="approved" if by_admin else "pending",
        requested_by=actor,
        requested_at=now,
        decided_by=actor if by_admin else "",
        decided_at=now if by_admin else None,
        reason="Saved by the LUMINA Admin" if by_admin else "",
    )
    db.add(row)
    db.flush()
    return row


def approval_statuses(db: Session, cfg: AgentConfig, files: dict[str, str]) -> dict[str, str]:
    """``{path: approved | pending | rejected}`` for the bundle's Python files."""
    py = {p: bb.sha256(t) for p, t in files.items() if bb.is_python(p)}
    if not py:
        return {}
    rows = db.scalars(select(ScriptApproval).where(ScriptApproval.config_id == cfg.id))
    found = {(r.path, r.sha256): r.status for r in rows}
    return {p: found.get((p, sha), "pending") for p, sha in py.items()}


def list_approvals(db: Session, status: str | None = None) -> list[ScriptApproval]:
    query = select(ScriptApproval).order_by(ScriptApproval.requested_at.desc()).limit(200)
    if status:
        query = query.where(ScriptApproval.status == status)
    return list(db.scalars(query))


def decide(
    db: Session, approval_id: uuid.UUID, approve: bool, reason: str, *, actor: str
) -> ScriptApproval:
    row = db.get(ScriptApproval, approval_id)
    if row is None:
        raise NotFound("That script approval doesn't exist.")
    if not approve and not reason.strip():
        raise Invalid("Say why the script is rejected, for the Project Admin.")
    before = row.status
    row.status = "approved" if approve else "rejected"
    row.decided_by = actor
    row.decided_at = datetime.now(UTC)
    row.reason = reason.strip()[:2000]
    cfg = db.get(AgentConfig, row.config_id)
    where = "global" if cfg is None or cfg.scope == GLOBAL else _project_key(db, cfg)
    audit.record(
        db,
        actor=actor,
        actor_role=AdminRole.lumina_admin,
        action="script.approved" if approve else "script.rejected",
        entity="script",
        entity_id=str(row.id),
        summary=f"{'Approved' if approve else 'Rejected'} {row.path} ({where})",
        before={"status": before},
        after={"status": row.status, "sha256": row.sha256, "reason": row.reason},
    )
    return row


def _project_key(db: Session, cfg: AgentConfig) -> str:
    project = db.get(Project, cfg.project_id) if cfg.project_id else None
    return project.key if project else "?"


def approval_place(db: Session, row: ScriptApproval) -> dict[str, Any]:
    """Where the script is: which bundle, and whether the draft or live version has it."""
    cfg = db.get(AgentConfig, row.config_id)
    project = db.get(Project, cfg.project_id) if cfg and cfg.project_id else None
    live = live_files(db, cfg) if cfg else {}
    draft = dict(cfg.draft) if cfg and cfg.draft is not None else None
    return {
        "scope": "global" if project is None else "project",
        "project_key": project.key if project else None,
        "project_name": project.name if project else None,
        "in_live": live.get(row.path) is not None and bb.sha256(live[row.path]) == row.sha256,
        "in_draft": draft is not None
        and draft.get(row.path) is not None
        and bb.sha256(draft[row.path]) == row.sha256,
    }


# -- what a turn gets ----------------------------------------------------------------------
@dataclass
class TurnSetup:
    """The global and project bundles a turn runs with, and their approved scripts."""

    global_bundle: bb.Bundle = field(default_factory=lambda: bb.Bundle(files={}))
    project_bundle: bb.Bundle = field(default_factory=lambda: bb.Bundle(files={}))
    record: dict[str, Any] = field(default_factory=dict)
    # Approved Python files: {("global" | "project", bundle path): sha256}
    approved: dict[tuple[str, str], str] = field(default_factory=dict)
    # LUMINA's own skills and sub-agents (phase 7), under the global and project layers.
    builtin_bundle: bb.Bundle = field(default_factory=lambda: bb.Bundle(files={}))

    def label(self) -> str:
        return label(self.record)

    def layers(self) -> list[tuple[str, bb.Bundle]]:
        """(scope, bundle), lowest first: a later layer replaces a name of an earlier one."""
        return [
            ("lumina", self.builtin_bundle),
            ("global", self.global_bundle),
            ("project", self.project_bundle),
        ]


def label(record: dict[str, Any] | None) -> str:
    """'global v3, project v5' (or 'project draft (test run)')."""
    if not record:
        return ""
    parts = []
    test = record.get("test") or {}
    for scope in ("global", "project"):
        if test.get("scope") == scope:
            parts.append(f"{scope} {test.get('of', 'draft')} (test run)")
        elif record.get(scope) is not None:
            off = record.get(f"{scope}_off")
            without = f" without {', '.join(off)}" if off else ""
            parts.append(f"{scope} v{record[scope]}{without}")
        else:
            parts.append(f"{scope}: none")
    return ", ".join(parts)


def _approved(db: Session, cfg: AgentConfig, files: dict[str, str], scope: str) -> dict:
    statuses = approval_statuses(db, cfg, files)
    return {
        (scope, p): bb.sha256(files[p]) for p, status in statuses.items() if status == "approved"
    }


def without_off(cfg: AgentConfig, files: dict[str, str]) -> dict[str, str]:
    """The files without the skills that an admin turned off."""
    gone = tuple(items.root_of(items.SKILL, n) for n in cfg.off or [])
    return {p: t for p, t in files.items() if not p.startswith(gone)} if gone else files


def switch_skill(
    db: Session,
    cfg: AgentConfig,
    project: Project | None,
    name: str,
    on: bool,
    *,
    actor: str,
    role: str,
) -> bool:
    """Turn a live skill on or off for new turns. Its files stay. False: it was so already."""
    if items.main_of(items.SKILL, name) not in live_files(db, cfg):
        raise NotFound(f"There is no skill {name} in use here.")
    off = set(cfg.off or [])
    if on == (name not in off):
        return False
    cfg.off = sorted(off - {name} if on else off | {name})
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="skill.on" if on else "skill.off",
        entity="agent_setup",
        entity_id=cfg.scope,
        summary=f"Turned the skill {name} {'on' if on else 'off'}, {_where(project)}",
        before={"on": not on},
        after={"on": on},
    )
    return True


def for_turn(db: Session, inv: Investigation, logs: bool) -> TurnSetup:
    from lumina import builtin  # noqa: PLC0415

    setup = TurnSetup(builtin_bundle=builtin.for_agent(inv.agent, logs))
    test: AgentConfigVersion | None = (
        db.get(AgentConfigVersion, inv.test_config_version_id)
        if inv.test_run and inv.test_config_version_id
        else None
    )
    for scope, project_id in (("global", None), ("project", inv.project_id)):
        cfg = find_config(db, project_id)
        if cfg is None:
            setup.record[scope] = None
            continue
        if test is not None and test.config_id == cfg.id:
            files = dict(test.files or {})
            setup.record["test"] = {"scope": scope, "of": test.note or "draft"}
            setup.record[scope] = None
        else:
            files = without_off(cfg, live_files(db, cfg))
            setup.record[scope] = cfg.live_number
            if cfg.off:
                setup.record[f"{scope}_off"] = list(cfg.off)
        parsed = bb.parse(files)
        if scope == "global":
            setup.global_bundle = parsed
        else:
            setup.project_bundle = parsed
        setup.approved.update(_approved(db, cfg, files, scope))
    return setup


# -- test runs -----------------------------------------------------------------------------
def start_test_run(
    db: Session,
    settings: Settings,
    cfg: AgentConfig,
    source: str,
    of: Investigation,
    *,
    actor: str,
    role: str,
    skill: items.Spec | None = None,
) -> Investigation:
    """Run the draft (or a version) on a copy of an investigation's inputs. The copy is a
    test run: left out of lists, the dashboard and stats. ``skill``: with this one as well, which
    is not live yet."""
    from lumina.harness import turns  # noqa: PLC0415
    from lumina.services.investigations import workspace  # noqa: PLC0415

    if cfg.scope != GLOBAL and of.project_id != cfg.project_id:
        raise Invalid("Pick an investigation of this project.")
    if of.status in (InvestigationStatus.preparing,):
        raise Conflict("That investigation's files are still being prepared.")
    # Hold it until the copy is made, so its files can't be deleted in the middle.
    db.refresh(of, with_for_update={"key_share": True, "of": Investigation})
    if of.files_deleted_at is not None:
        raise Conflict(
            "The log files of that investigation were deleted. Pick one that still has them."
        )
    src = workspace(settings, of.id) / "inputs"
    if not (src / "ticket.md").is_file():
        raise Conflict("That investigation has no inputs to copy.")
    files = without_off(cfg, files_of(db, cfg, source))
    what = "the draft" if source == "draft" else "the live version" if source == "live" else ""
    what = what or f"v{source.lstrip('v')}"
    note = source if source in ("draft", "live") else f"v{source.lstrip('v')}"
    if skill is not None:
        root = items.root_of(items.SKILL, skill.name)
        files = {p: t for p, t in files.items() if not p.startswith(root)}
        files |= items.build(skill, files)
        what = note = f"the skill {skill.name}"
    snapshot = AgentConfigVersion(
        config_id=cfg.id,
        number=None,
        kind="test",
        files=files,
        note=note,
        created_by=actor,
        created_role=role,
    )
    db.add(snapshot)
    db.flush()
    model_id = of.model_id
    model = db.get(LlmModel, model_id) if model_id else None
    if model is None or not model.enabled:
        model = of.project.default_model
    if model is None or not model.enabled:
        raise Invalid("The investigation's model is no longer available, nor is a default.")
    inv = Investigation(
        project_id=of.project_id,
        ticket_id=of.ticket_id,
        ticket_key=of.ticket_key,
        title=f"Test run: {of.title}"[:200],
        description=of.description,
        additional_request=of.additional_request,
        agent=of.agent,
        model_id=model.id,
        model_name=model.name,
        comment_ids=list(of.comment_ids or []),
        started_by=actor,
        started_by_id=people.person_id_of(db),
        status=InvestigationStatus.queued,
        status_detail=f"Test run of {what} of the agent setup.",
        graph_version_id=of.graph_version_id,
        logs_versions=of.logs_versions,
        test_run=True,
        test_of_id=of.id,
        test_config_version_id=snapshot.id,
    )
    for f in of.files:
        if not (src / f.input_path).is_file():
            continue  # added, but its turn hasn't begun
        inv.files.append(
            InvestigationFile(
                position=f.position,
                source=f.source,
                source_id=f.source_id,
                source_name=f.source_name,
                sha256=f.sha256,
                member=f.member,
                size=f.size,
                input_path=f.input_path,
                why=f.why,
                good_run=f.good_run,
            )
        )
    inv.input_bytes = sum(f.size for f in inv.files)
    db.add(inv)
    db.flush()
    dest = workspace(settings, inv.id) / "inputs"
    if dest.exists():
        shutil.rmtree(dest)
    for path in src.rglob("*"):
        if path.is_file():
            archives.link_or_copy(path, dest / path.relative_to(src))
    turns.enqueue(db, inv, TurnKind.start, people.starter(inv))
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="agent_setup.test_run",
        entity="agent_setup",
        entity_id=cfg.scope,
        summary=f"Started a test run of {what} on {of.ticket_key or of.title[:60]}",
        after={"investigation": str(inv.id), "of": str(of.id)},
    )
    return inv


def test_runs(db: Session, cfg: AgentConfig, limit: int = 30) -> list[Investigation]:
    return list(
        db.scalars(
            select(Investigation)
            .join(AgentConfigVersion, AgentConfigVersion.id == Investigation.test_config_version_id)
            .where(Investigation.test_run.is_(True), AgentConfigVersion.config_id == cfg.id)
            .order_by(Investigation.created_at.desc())
            .limit(limit)
        ).unique()
    )
