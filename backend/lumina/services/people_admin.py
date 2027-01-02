"""The page People in LUMINA Admin: who has which role, their logins, who is blocked, whose a typed
name is.

People are here once a LUMINA Admin gave them an ID and a password (F-40), or once they signed in
with their company account (or tried it as LUMINA Admin). They are never deleted, because what they
did points to them. Someone whose login was removed and who has no company account isn't shown.

While company sign-in is off, roles count for whoever has a login. While it is on, they count for
company accounts, and of the logins only those of LUMINA Admins open something (identity.py).
"""

import re
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from lumina import audit
from lumina.errors import Conflict, Invalid, NotFound
from lumina.identity import PASSWORD_ONLY, AdminContext, clean_name
from lumina.models import (
    AdminRole,
    AdminSession,
    Investigation,
    Login,
    McpKey,
    Person,
    PersonRole,
    Project,
    SignIn,
    TypedName,
)
from lumina.security import hash_password
from lumina.services import access, logins, people, sign_in

ROLE_NAMES = {
    AdminRole.lumina_admin: "LUMINA Admin",
    AdminRole.project_admin: "Project Admin",
    AdminRole.graph_manager: "Graph Manager",
    AdminRole.user: "User",
}


@dataclass
class Shown:
    """A person with everything the page shows about them."""

    person: Person
    login: Login | None = None
    admin: bool = False
    roles: list[tuple[PersonRole, Project]] = field(default_factory=list)
    names: list[TypedName] = field(default_factory=list)
    mcp_keys: int = 0
    signed_in: bool = False


@dataclass
class Earlier:
    """What someone looked after with their ID, and their company account doesn't have yet."""

    shown: Shown
    accounts: list[Person]  # company accounts with the same name


@dataclass
class OldName:
    """A typed name that belongs to nobody yet."""

    name: str
    investigations: int = 0
    mcp_keys: int = 0
    last_at: datetime | None = None


# --- Reading ----------------------------------------------------------------------------------


def find(
    db: Session,
    q: str = "",
    project_id: uuid.UUID | None = None,
    limit: int = 200,
    no_role: bool = False,
) -> tuple[list[Shown], int]:
    """People by name, those who may do something first. With a project: who has a role in it.
    ``no_role``: who has none at all. While company sign-in is on, an ID that opens nothing now
    isn't listed next to the person's company account: :func:`earlier` has it."""
    with_id = select(Login.person_id)
    if people.sign_in_required(db):
        with_id = with_id.join(PersonRole, PersonRole.person_id == Login.person_id).where(
            PersonRole.role == AdminRole.lumina_admin
        )
    query = select(Person).where(or_(Person.issuer != logins.ISSUER, Person.id.in_(with_id)))
    if q.strip():
        word = q.strip()
        typed = select(TypedName.person_id).where(TypedName.name.icontains(word, autoescape=True))
        ids = select(Login.person_id).where(Login.login_id.icontains(word, autoescape=True))
        query = query.where(
            or_(
                Person.name.icontains(word, autoescape=True),
                Person.email.icontains(word, autoescape=True),
                Person.id.in_(typed),
                Person.id.in_(ids),
            )
        )
    if project_id is not None:
        query = query.where(
            Person.id.in_(select(PersonRole.person_id).where(PersonRole.project_id == project_id))
        )
    has_role = Person.id.in_(select(PersonRole.person_id))
    if no_role:
        query = query.where(~has_role)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(query.order_by(has_role.desc(), func.lower(Person.name)).limit(limit))
    return _show(db, list(rows)), total


def show(db: Session, person: Person) -> Shown:
    return _show(db, [person])[0]


def _show(db: Session, rows: list[Person]) -> list[Shown]:
    shown = {p.id: Shown(p) for p in rows}
    ids = list(shown)
    for login in db.scalars(select(Login).where(Login.person_id.in_(ids))):
        shown[login.person_id].login = login
    roles = db.execute(
        select(PersonRole, Project)
        .outerjoin(Project, Project.id == PersonRole.project_id)
        .where(PersonRole.person_id.in_(ids))
        .order_by(Project.name)
    )
    for role, project in roles:
        if role.project_id is None:
            shown[role.person_id].admin = role.role == AdminRole.lumina_admin
        elif project.deleted_at is None:
            shown[role.person_id].roles.append((role, project))
    names = db.scalars(
        select(TypedName).where(TypedName.person_id.in_(ids)).order_by(TypedName.name)
    )
    owner: dict[str, uuid.UUID] = {}
    for name in names:
        shown[name.person_id].names.append(name)
        owner[name.key] = name.person_id
    for key in db.scalars(select(McpKey).where(McpKey.revoked_at.is_(None))):
        whose = key.person_id or owner.get(people.name_key(key.user_name))
        if whose in shown:
            shown[whose].mcp_keys += 1
    now = datetime.now(UTC)
    company = select(SignIn.person_id).where(
        SignIn.person_id.in_(ids), SignIn.ended_at.is_(None), SignIn.expires_at > now
    )
    login_too = select(AdminSession.person_id).where(
        AdminSession.person_id.in_(ids),
        AdminSession.revoked_at.is_(None),
        AdminSession.expires_at > now,
    )
    for person_id in db.scalars(company.union(login_too)):
        shown[person_id].signed_in = True
    return list(shown.values())


_IN_BRACKETS = re.compile(r"\(.*?\)|\[.*?\]")


def _words(name: str) -> frozenset[str]:
    """The words of a name, without accents, order or what stands in brackets: a company account can
    say "Iyer, Meera (XY)" where someone typed "Meera Iyer"."""
    plain = "".join(
        c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c)
    ).casefold()
    return frozenset(re.findall(r"\w+", _IN_BRACKETS.sub(" ", plain)))


def _same_person(login: Login, name: str, account: Person) -> bool:
    """Do an ID and a company account look like the same person? Only a proposal: a LUMINA Admin
    decides."""
    email = account.email.casefold()
    if login.login_id in (email, email.partition("@")[0]):
        return True
    mine, theirs = _words(name), _words(account.name)
    return mine == theirs or (len(mine) > 1 and mine <= theirs)


def earlier(db: Session) -> list[Earlier]:
    """The roles that people had with an ID of their own, from before company sign-in was on, as
    long as no company account with their name has them. Nobody gets one by itself."""
    if not people.sign_in_required(db):
        return []
    rows = db.scalars(
        select(Person)
        .join(Login, Login.person_id == Person.id)
        .where(
            Login.shared.is_(False),
            Person.issuer == logins.ISSUER,
            Person.blocked_at.is_(None),
            Person.id.in_(select(PersonRole.person_id)),
        )
        .order_by(func.lower(Person.name))
    )
    before = [s for s in _show(db, list(rows)) if s.login and (s.admin or s.roles)]
    if not before:
        return []
    accounts = list(
        db.scalars(
            select(Person)
            .where(Person.issuer != logins.ISSUER, Person.blocked_at.is_(None))
            .order_by(func.lower(Person.name), Person.email)
        )
    )
    held: dict[uuid.UUID, dict[uuid.UUID | None, str]] = {}
    for person_id, project_id, role in db.execute(
        select(PersonRole.person_id, PersonRole.project_id, PersonRole.role).where(
            PersonRole.role != AdminRole.user
        )
    ):
        held.setdefault(person_id, {})[project_id] = role

    found = []
    for s in before:
        assert s.login is not None
        fits = [a for a in accounts if _same_person(s.login, s.person.name, a)]
        wanted = {project.id for _, project in s.roles} | ({None} if s.admin else set())

        def has_all(account: Person, wanted: set[uuid.UUID | None] = wanted) -> bool:
            roles = held.get(account.id, {})
            return None in roles or wanted <= roles.keys()

        if not any(has_all(a) for a in fits):
            found.append(Earlier(s, fits))
    return found


def names_without_person(db: Session) -> list[OldName]:
    """Every name that was typed and belongs to nobody yet, the last used first."""
    taken = set(db.scalars(select(TypedName.key)))
    found: dict[str, OldName] = {}

    def at(name: str) -> OldName | None:
        key = people.name_key(name)
        if not key or key in taken or name == PASSWORD_ONLY:
            return None
        return found.setdefault(key, OldName(name))

    started = db.execute(
        select(
            Investigation.started_by,
            func.count(Investigation.id),
            func.max(Investigation.created_at),
        )
        .where(Investigation.started_by_id.is_(None))
        .group_by(Investigation.started_by)
        .order_by(func.max(Investigation.created_at).desc())
    )
    for name, count, last_at in started:
        old = at(name)
        if old is not None:
            old.investigations += count
            old.last_at = max(filter(None, (old.last_at, last_at)))
    keys = select(McpKey.user_name, McpKey.last_used_at).where(
        McpKey.person_id.is_(None), McpKey.revoked_at.is_(None)
    )
    for name, used_at in db.execute(keys):
        old = at(name)
        if old is not None:
            old.mcp_keys += 1
            old.last_at = max(filter(None, (old.last_at, used_at)), default=None)
    first = datetime.min.replace(tzinfo=UTC)
    return sorted(found.values(), key=lambda o: o.last_at or first, reverse=True)


def get(db: Session, person_id: uuid.UUID) -> Person:
    person = db.get(Person, person_id)
    if person is None:
        raise NotFound("That person doesn't exist.")
    return person


# --- Changing ---------------------------------------------------------------------------------


def _record(
    db: Session, admin: AdminContext, action: str, person: Person, summary: str, **values
) -> None:
    audit.record(
        db,
        actor=admin.actor,
        actor_role=admin.role,
        action=action,
        entity="person",
        entity_id=str(person.id),
        summary=summary,
        **values,
    )


def _is_me(db: Session, person: Person) -> bool:
    return person.id in (people.person_id_of(db), people.actor_id_of(db))


def _keep_an_admin(db: Session, person: Person) -> None:
    """Someone must be able to open LUMINA Admin with an ID and a password, always. While company
    sign-in is on, someone must be LUMINA Admin with their company account as well."""
    if [p.id for p in logins.admins(db)] == [person.id]:
        raise Conflict(
            f"{person.name} has the only login that opens LUMINA Admin. Make another LUMINA Admin "
            "first."
        )
    cfg = sign_in.get_config(db)
    if cfg.mode != "on":
        return
    left = people.admins(db, cfg.issuer)
    if [p.id for p in left] == [person.id]:
        raise Conflict(
            f"{person.name} is the only LUMINA Admin. Give someone else that role first."
        )


def _new_name(name: str) -> str:
    cleaned = clean_name(name)
    if cleaned is None or cleaned == PASSWORD_ONLY:
        raise Invalid("Type the person's name, 1 to 80 characters.")
    return cleaned


def add(
    db: Session,
    name: str,
    login_id: str,
    password: str,
    roles: list[tuple[uuid.UUID | None, str]],
    admin: AdminContext,
) -> Person:
    """A new person with an ID, a first password that opens only the form for their own, and at
    least one role: (project, role), or (None, lumina_admin)."""
    name, login_id = _new_name(name), logins.clean_id(login_id)
    logins.check_new(password)
    if not roles:
        raise Invalid("Choose what the person looks after.")
    if len({project_id for project_id, _ in roles}) != len(roles):
        raise Invalid("Choose one role for each project.")
    if people.sign_in_required(db) and (None, AdminRole.lumina_admin) not in roles:
        raise Conflict(
            "Company sign-in is on, so this ID would open nothing. Give the role to the person's "
            "company account: it is here once they have signed in."
        )
    if logins.find(db, login_id) is not None:
        raise Conflict(f"The ID {login_id} is taken. Choose another one.")
    person = logins.new_person(name)
    db.add(
        Login(
            person=person,
            login_id=login_id,
            password_hash=hash_password(password),
            must_change=True,
            created_by=admin.actor,
        )
    )
    db.flush()
    _record(
        db,
        admin,
        "person.add",
        person,
        f"{name} added with the ID {login_id}",
        after={"id": login_id},
    )
    for project_id, role in roles:
        set_role(db, person.id, project_id, role, admin)
    return person


def _login_of(db: Session, person: Person) -> Login:
    login = db.get(Login, person.id)
    if login is None:
        raise NotFound(f"{person.name} has no ID and password.")
    return login


def set_password(db: Session, person_id: uuid.UUID, password: str, admin: AdminContext) -> Person:
    """A new first password for someone who forgot theirs. They choose their own with it. A shared
    login just gets the new password. All sign-ins with it end."""
    person = get(db, person_id)
    login = _login_of(db, person)
    if _is_me(db, person):
        raise Conflict("Change your own password on the page My password.")
    logins.check_new(password)
    login.password_hash, login.must_change = hash_password(password), not login.shared
    own = admin.here.session.id if admin.here else None  # they may use this shared login now
    logins.end_sessions(db, person.id, but=own)
    _record(db, admin, "person.password", person, f"New password for the login {login.login_id}")
    return person


def remove_login(db: Session, person_id: uuid.UUID, admin: AdminContext) -> None:
    """The ID and password open nothing any more, and the ID can be given again. Without a company
    account the roles go too. What the person did stays."""
    person = get(db, person_id)
    login = _login_of(db, person)
    if admin.here is not None and admin.here.login.person_id == person.id:
        raise Conflict("You are signed in with this login. Sign in with another one to remove it.")
    _keep_an_admin(db, person)
    logins.end_sessions(db, person.id)
    if person.issuer == logins.ISSUER:
        db.execute(delete(PersonRole).where(PersonRole.person_id == person.id))
    db.delete(login)
    _record(
        db,
        admin,
        "person.login_remove",
        person,
        f"The login {login.login_id} of {person.name} removed",
        before={"id": login.login_id},
    )
    db.flush()


def set_role(
    db: Session,
    person_id: uuid.UUID,
    project_id: uuid.UUID | None,
    role: str | None,
    admin: AdminContext,
) -> Person:
    """Give a person a role in a project, or (without a project) the role LUMINA Admin. It takes
    the place of the one they had there; None takes it away."""
    person = get(db, person_id)
    project = None
    if project_id is None:
        if role not in (None, AdminRole.lumina_admin):
            raise Invalid(f"Choose the project for the role {ROLE_NAMES[AdminRole(role)]}.")
    else:
        if role == AdminRole.lumina_admin:
            raise Invalid("A LUMINA Admin is that for every project.")
        project = db.get(Project, project_id)
        if project is None or project.deleted_at is not None:
            raise NotFound("That project doesn't exist.")
        if role == AdminRole.user and person.issuer == logins.ISSUER:
            raise Invalid(f"{person.name} has no company account. Only those are Users.")
    row = db.scalar(
        select(PersonRole)
        .where(
            PersonRole.person_id == person.id,
            PersonRole.project_id.is_(None)
            if project_id is None
            else PersonRole.project_id == project_id,
        )
        .with_for_update()
    )
    before = row.role if row else None
    if role == before:
        return person
    if before == AdminRole.lumina_admin:
        _keep_an_admin(db, person)
    if role is None:
        db.delete(row)
    elif row is None:
        db.add(
            PersonRole(person_id=person.id, project_id=project_id, role=role, given_by=admin.actor)
        )
    else:
        row.role, row.given_by, row.given_at = role, admin.actor, datetime.now(UTC)
    if project is not None and role is not None:
        access.close(db, project, person.id, admin.actor)
    where = f" of {project.key}" if project else ""
    summary = (
        f"{person.name} is now {ROLE_NAMES[AdminRole(role)]}{where}"
        if role
        else f"{person.name} is no longer {ROLE_NAMES[AdminRole(before)]}{where}"
    )
    place = {"project": project.key} if project else {}
    _record(
        db,
        admin,
        "person.role",
        person,
        summary,
        before={"role": before, **place},
        after={"role": role, **place},
    )
    db.flush()
    return person


def give_earlier(
    db: Session, person_id: uuid.UUID, from_id: uuid.UUID, admin: AdminContext
) -> list[tuple[uuid.UUID | None, str]]:
    """Give a company account what the same person looked after with their ID. A role that it has in
    one of these projects stays as it is. Returns what is new."""
    account, before = get(db, person_id), get(db, from_id)
    if account.issuer == logins.ISSUER:
        raise Invalid(f"{account.name} has no company account.")
    has = people.roles_of(db, account.id)
    given = []
    for project_id, role in people.roles_of(db, before.id).items():
        project = db.get(Project, project_id) if project_id else None
        if project is not None and project.deleted_at is not None:
            continue
        if has.get(project_id, AdminRole.user) == AdminRole.user:
            set_role(db, account.id, project_id, role, admin)
            given.append((project_id, role))
    return given


def block(db: Session, person_id: uuid.UUID, admin: AdminContext) -> Person:
    """Nobody gets in with this account or login any more, at once. Their MCP keys rest. Their roles
    stay, for the day they are let in again."""
    person = get(db, person_id)
    if person.blocked_at is not None:
        raise Conflict(f"{person.name} is blocked already.")
    if _is_me(db, person):
        raise Conflict("You can't block yourself. Another LUMINA Admin can.")
    if admin.here is not None and admin.here.login.person_id == person.id:
        raise Conflict("You are signed in with this login. Sign in with another one to block it.")
    _keep_an_admin(db, person)
    now = datetime.now(UTC)
    person.blocked_at, person.blocked_by = now, admin.actor
    db.execute(
        update(SignIn)
        .where(SignIn.person_id == person.id, SignIn.ended_at.is_(None))
        .values(ended_at=now)
    )
    own = admin.here.session.id if admin.here else None
    logins.end_sessions(db, person.id)
    logins.end_shared_sessions(db, but=own)
    _record(db, admin, "person.block", person, f"{person.name} blocked")
    return person


def unblock(db: Session, person_id: uuid.UUID, admin: AdminContext) -> Person:
    person = get(db, person_id)
    if person.blocked_at is None:
        raise Conflict(f"{person.name} isn't blocked.")
    person.blocked_at, person.blocked_by = None, ""
    _record(db, admin, "person.unblock", person, f"{person.name} no longer blocked")
    return person


def link_name(db: Session, person_id: uuid.UUID, name: str, admin: AdminContext) -> Person:
    """Say that a name typed earlier is this person's."""
    person = get(db, person_id)
    cleaned = clean_name(name)
    if cleaned is None or cleaned == PASSWORD_ONLY:
        raise Invalid("Choose a name that someone typed, 1 to 80 characters.")
    key = people.name_key(cleaned)
    row = db.get(TypedName, key)
    if row is not None:
        whose = get(db, row.person_id)
        raise Conflict(f"The name {row.name} belongs to {whose.name} already.")
    db.add(TypedName(key=key, name=cleaned, person_id=person.id, linked_by=admin.actor))
    _record(
        db,
        admin,
        "person.name_link",
        person,
        f"The typed name {cleaned} belongs to {person.name}",
        after={"name": cleaned},
    )
    db.flush()
    return person


def unlink_name(db: Session, person_id: uuid.UUID, name: str, admin: AdminContext) -> Person:
    person = get(db, person_id)
    row = db.get(TypedName, people.name_key(name))
    if row is None or row.person_id != person.id:
        raise NotFound(f"The name {name} doesn't belong to {person.name}.")
    db.delete(row)
    _record(
        db,
        admin,
        "person.name_unlink",
        person,
        f"The typed name {row.name} no longer belongs to {person.name}",
        before={"name": row.name},
    )
    db.flush()
    return person
