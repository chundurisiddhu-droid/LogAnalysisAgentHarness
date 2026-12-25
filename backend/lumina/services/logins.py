"""Signing in with an ID and a password (docs/15 F-40).

Every LUMINA Admin, Project Admin and Graph Manager has a login of their own. One sign-in opens
everything that person's roles allow, in all their projects. People who only investigate need none:
they type a name. Making, resetting and removing logins is in services/people_admin.py.

A login can be *shared*: until 0.20 a role had one password for everyone, and the update made logins
of them. The first login of a new install (``lumina set-admin-password``) is one too. What is done
with it is recorded under the typed name, because LUMINA can't know who it was.

With company sign-in on, people have their roles with their company account. Then only the logins of
LUMINA Admins still open something, for the day the company sign-in is down.
"""

import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from lumina import audit
from lumina.errors import Conflict, Forbidden, Invalid, LuminaError
from lumina.models import AdminRole, AdminSession, Login, Person, PersonRole
from lumina.security import (
    MIN_PASSWORD_LENGTH,
    hash_password,
    new_token,
    token_hash,
    verify_password,
)
from lumina.services import people

ISSUER = "lumina"  # Person.issuer of someone without a company account
FIRST_ID = "admin"  # the shared login of the LUMINA Admin
SESSION_ROLE = "login"
_ID = re.compile(r"[a-z0-9][a-z0-9._@-]{1,63}")
# Compared with when the ID doesn't exist, so that the answer takes as long as for one that does.
_NOBODY = hash_password(new_token())


class NotSignedIn(LuminaError):
    status_code = 401


class WrongPassword(NotSignedIn):
    pass


@dataclass(frozen=True)
class Here:
    """Someone signed in with a login."""

    session: AdminSession
    login: Login
    # Project -> role in it. None stands for LUMINA as a whole.
    roles: Mapping[uuid.UUID | None, str]

    @property
    def is_admin(self) -> bool:
        return self.roles.get(None) == AdminRole.lumina_admin


# --- IDs and passwords ---------------------------------------------------------------------------


def clean_id(raw: str) -> str:
    """The ID as it is stored. Capitals make no difference."""
    login_id = raw.strip().lower()
    if not _ID.fullmatch(login_id):
        raise Invalid(
            "An ID has 2 to 64 characters: letters, digits, dot, dash, underscore and @. It starts "
            "with a letter or a digit."
        )
    return login_id


def check_new(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise Invalid(f"The password needs at least {MIN_PASSWORD_LENGTH} characters.")


def find(db: Session, raw_id: str) -> Login | None:
    return db.scalar(select(Login).where(Login.login_id == raw_id.strip().lower()))


def new_person(name: str) -> Person:
    """Someone without a company account."""
    person_id = uuid.uuid4()
    return Person(id=person_id, issuer=ISSUER, subject=str(person_id), name=name)


def admins(db: Session) -> list[Person]:
    """Who can open LUMINA Admin with a login. Their roles are locked until the transaction ends,
    so that two people can't take them from each other in the same moment."""
    return list(
        db.scalars(
            select(Person)
            .join(PersonRole, PersonRole.person_id == Person.id)
            .join(Login, Login.person_id == Person.id)
            .where(
                PersonRole.project_id.is_(None),
                PersonRole.role == AdminRole.lumina_admin,
                Person.blocked_at.is_(None),
            )
            .order_by(PersonRole.id)
            .with_for_update(of=PersonRole)
        )
    )


def an_admin_exists(db: Session) -> bool:
    return bool(
        db.scalar(
            select(func.count())
            .select_from(Login)
            .join(PersonRole, PersonRole.person_id == Login.person_id)
            .where(PersonRole.project_id.is_(None), PersonRole.role == AdminRole.lumina_admin)
        )
    )


def shared_ids(
    db: Session, project_id: uuid.UUID | None = None, roles: tuple[str, ...] = ()
) -> list[str]:
    """The shared logins for LUMINA Admin, or for a role in this project. The sign-in page names
    them, for people who know the password from before and never had an ID."""
    if project_id is not None and people.sign_in_required(db):
        return []
    here = (
        PersonRole.project_id.is_(None)
        if project_id is None
        else PersonRole.project_id == project_id
    )
    return list(
        db.scalars(
            select(Login.login_id)
            .join(Person, Person.id == Login.person_id)
            .join(PersonRole, PersonRole.person_id == Login.person_id)
            .where(
                Login.shared.is_(True),
                Person.blocked_at.is_(None),
                here,
                PersonRole.role.in_(roles or (AdminRole.lumina_admin,)),
            )
            .order_by(Login.login_id)
        )
    )


# --- Signing in and out --------------------------------------------------------------------------


def check(db: Session, raw_id: str, password: str) -> Login:
    """The login with this ID and password. Anything else gets the same answer."""
    login = find(db, raw_id)
    if not verify_password(password, login.password_hash if login else _NOBODY) or login is None:
        raise WrongPassword("The ID or the password is not right.")
    if login.person.blocked_at is not None:
        raise Forbidden("This login is blocked. A LUMINA Admin can let you in again.")
    if people.sign_in_required(db) and not people.is_admin(people.as_caller(db, login.person)):
        raise Forbidden(
            "Company sign-in is on, so this login opens nothing. A LUMINA Admin gives your company "
            "account the role on the page People."
        )
    return login


def sign_in(db: Session, login: Login, *, actor: str, hours: int) -> tuple[str, AdminSession]:
    """``actor`` is who is recorded: the person, or for a shared login the typed name."""
    if login.must_change:
        raise Conflict("Choose your own password first.")
    token, now = new_token(), datetime.now(UTC)
    session = AdminSession(
        token_hash=token_hash(token),
        person_id=login.person_id,
        role=SESSION_ROLE,
        actor_name=actor,
        expires_at=now + timedelta(hours=hours),
    )
    db.add(session)
    login.person.last_sign_in_at = now
    _record(db, login, actor, "login.sign_in", f"Signed in as {login.login_id}")
    return token, session


def current(db: Session, token: str | None) -> Here | None:
    """The sign-in behind a token, unless it ended, or its login was blocked or removed."""
    if not token:
        return None
    row = db.execute(
        select(AdminSession, Login)
        .join(Login, Login.person_id == AdminSession.person_id)
        .where(AdminSession.token_hash == token_hash(token))
    ).one_or_none()
    if row is None:
        return None
    session, login = row
    if session.revoked_at is not None or session.expires_at <= datetime.now(UTC):
        return None
    if login.person.blocked_at is not None or login.must_change:
        return None
    here = Here(session, login, people.roles_of(db, login.person_id))
    if not here.is_admin and people.sign_in_required(db):
        return None  # people have the role with their company account now
    return here


def sign_out(db: Session, here: Here) -> None:
    here.session.revoked_at = datetime.now(UTC)
    _record(
        db,
        here.login,
        here.session.actor_name,
        "login.sign_out",
        f"Signed out as {here.login.login_id}",
    )


def end_sessions(db: Session, *person_ids: uuid.UUID, but: uuid.UUID | None = None) -> None:
    """End the sign-ins with these people's logins, except one."""
    ending = update(AdminSession).where(
        AdminSession.person_id.in_(person_ids), AdminSession.revoked_at.is_(None)
    )
    if but is not None:
        ending = ending.where(AdminSession.id != but)
    db.execute(ending.values(revoked_at=datetime.now(UTC)))


def end_shared_sessions(db: Session, but: uuid.UUID | None = None) -> None:
    """Someone who must stay out may have used a shared login, which knows only a typed name. So all
    of these sign-ins end; whoever still needs one signs in again."""
    end_sessions(db, *db.scalars(select(Login.person_id).where(Login.shared.is_(True))), but=but)


# --- One's own password --------------------------------------------------------------------------


def choose_password(
    db: Session, login: Login, old: str, new: str, *, actor: str, keep: uuid.UUID | None = None
) -> None:
    """A person (or whoever uses a shared login) sets a new password. Every other sign-in with this
    login ends."""
    if login.shared and main_role(people.roles_of(db, login.person_id)) != AdminRole.lumina_admin:
        raise Forbidden(
            "Several people use this login, so a LUMINA Admin changes its password, on the page "
            "People."
        )
    check_new(new)
    if new == old:
        raise Invalid("Choose another password than the one you have now.")
    login.password_hash, login.must_change = hash_password(new), False
    end_sessions(db, login.person_id, but=keep)
    _record(db, login, actor, "login.password", f"Password of the login {login.login_id} changed")


# --- The first login, and the server console -----------------------------------------------------


def ensure_first(db: Session, password: str | None) -> bool:
    """On first start, make the login of the LUMINA Admin with LUMINA_ADMIN_PASSWORD. Returns True
    if it was made now."""
    if not password or an_admin_exists(db):
        return False
    set_admin(db, FIRST_ID, password, actor="LUMINA setup")
    db.commit()
    return True


def set_admin(
    db: Session, raw_id: str, password: str, *, actor: str, name: str | None = None
) -> Login:
    """Whoever is at the server's console can always get in: this makes a login that opens LUMINA
    Admin, or gives an existing one a new password, that role, and lets it in if it was blocked."""
    login_id = clean_id(raw_id)
    check_new(password)
    login = find(db, login_id)
    if login is None:
        shared = login_id == FIRST_ID
        person = new_person(name or ("LUMINA Admin" if shared else login_id))
        login = Login(person=person, login_id=login_id, shared=shared, created_by=actor)
        db.add(login)
        summary = f"Login {login_id} made for LUMINA Admin"
    else:
        summary = f"Password of the login {login_id} set, as LUMINA Admin"
    login.password_hash, login.must_change = hash_password(password), False
    login.person.blocked_at, login.person.blocked_by = None, ""
    db.flush()
    if people.roles_of(db, login.person_id).get(None) != AdminRole.lumina_admin:
        db.add(PersonRole(person_id=login.person_id, role=AdminRole.lumina_admin, given_by=actor))
    end_sessions(db, login.person_id)
    _record(db, login, actor, "login.console", summary)
    db.flush()
    return login


def _record(db: Session, login: Login, actor: str, action: str, summary: str) -> None:
    audit.record(
        db,
        actor=actor,
        actor_role=main_role(people.roles_of(db, login.person_id)),
        action=action,
        entity="login",
        entity_id=login.login_id,
        summary=summary,
    )


def main_role(roles: Mapping[uuid.UUID | None, str]) -> str:
    """For the audit log: the one role that says most about what someone may do."""
    for role in (AdminRole.lumina_admin, AdminRole.project_admin, AdminRole.graph_manager):
        if role in roles.values():
            return role
    return "user"
