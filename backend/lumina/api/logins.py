"""Signing in with an ID and a password: LUMINA Admins, Project Admins, Graph Managers (F-40)."""

import threading
import time
import uuid
from collections import deque

from fastapi import APIRouter, HTTPException, status
from sqlalchemy.orm import Session

from lumina import audit
from lumina.identity import PASSWORD_ONLY, AppSettings, Db, LoginCaller, LoginHere, OpenDb
from lumina.models import AdminRole, Login
from lumina.schemas import LoginIn, LoginOut, LoginRole, PasswordChange
from lumina.services import logins, people

router = APIRouter(prefix="/api/v1/auth", tags=["sign-in"])
# Not behind identity.caller: a LUMINA Admin gets in without a company sign-in.
open_router = APIRouter(prefix="/api/v1/auth", tags=["sign-in"])


class _Throttle:
    """Slows down password guessing: at most 10 wrong passwords in 15 minutes for one ID, and 100
    for all of them together. So nobody can lock everyone out by guessing at one."""

    def __init__(self, per_id: int = 10, overall: int = 100, window_s: float = 900) -> None:
        self.per_id, self.overall, self.window_s = per_id, overall, window_s
        self._failures: deque[tuple[float, str]] = deque()
        self._lock = threading.Lock()

    def retry_after(self, login_id: str) -> int:
        """Seconds to wait, or 0."""
        with self._lock:
            now = time.monotonic()
            while self._failures and now - self._failures[0][0] > self.window_s:
                self._failures.popleft()
            of_id = [at for at, who in self._failures if who == login_id]
            for times, limit in (
                (of_id, self.per_id),
                ([at for at, _ in self._failures], self.overall),
            ):
                if len(times) >= limit:
                    return int(self.window_s - (now - times[-limit])) + 1
            return 0

    def failed(self, login_id: str) -> None:
        with self._lock:
            self._failures.append((time.monotonic(), login_id))

    def passed(self, login_id: str) -> None:
        with self._lock:
            self._failures = deque(f for f in self._failures if f[1] != login_id)

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()


throttle = _Throttle()


def _not_too_often(login_id: str) -> None:
    wait = throttle.retry_after(login_id)
    if wait:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Too many wrong passwords. Try again in {wait // 60 + 1} minutes.",
            headers={"Retry-After": str(wait)},
        )


def roles_out(db: Session, person_id: uuid.UUID) -> list[LoginRole]:
    return [
        LoginRole(
            project_key=project.key,
            project_name=project.name,
            role=role.role,
            given_by=role.given_by,
            given_at=role.given_at,
        )
        for role, project in people.looks_after(db, person_id)
    ]


def login_out(db: Session, login: Login) -> LoginOut:
    """Whose login it is, and what it opens. Without a token."""
    return LoginOut(
        must_change=login.must_change,
        name=login.person.name,
        login_id=login.login_id,
        shared=login.shared,
        admin=people.roles_of(db, login.person_id).get(None) == AdminRole.lumina_admin,
        roles=roles_out(db, login.person_id),
    )


@open_router.post("/login", response_model=LoginOut)
def sign_in(body: LoginIn, who: LoginCaller, db: OpenDb, settings: AppSettings) -> LoginOut:
    """One login for everything that the person's roles allow. With a first password that a LUMINA
    Admin made, the answer says ``must_change`` and has no token: send ``new_password`` too. For a
    login that several people use, it says ``name_needed`` until the request has a name."""
    people.set_caller(db, who)
    asked = body.login_id.strip().lower()
    _not_too_often(asked)
    try:
        login = logins.check(db, asked, body.password)
    except logins.WrongPassword:
        throttle.failed(asked)
        known = logins.find(db, asked) is not None
        audit.record(
            db,
            actor=who.name if who else PASSWORD_ONLY,
            actor_role="user",
            action="login.failed",
            entity="login",
            # Not what was typed: people type their password into the wrong field.
            entity_id=asked if known else "",
            summary=f"Wrong password for the login {asked}" if known else "Wrong ID",
        )
        db.commit()
        raise
    throttle.passed(asked)
    if login.shared:
        if who is None:
            out = login_out(db, login)
            out.name_needed = True
            return out
        actor = who.name
    else:
        actor = login.person.name
        people.set_login(db, login.person_id)
    if login.must_change:
        if not body.new_password:
            return login_out(db, login)
        logins.choose_password(db, login, body.password, body.new_password, actor=actor)
    token, session = logins.sign_in(db, login, actor=actor, hours=settings.admin_session_hours)
    db.commit()
    out = login_out(db, login)
    out.token, out.expires_at = token, session.expires_at
    return out


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def sign_out(here: LoginHere, db: Db) -> None:
    logins.sign_out(db, here)
    db.commit()


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(body: PasswordChange, here: LoginHere, db: Db) -> None:
    """Change one's own password. This sign-in goes on, every other one with the login ends."""
    login_id = here.login.login_id
    _not_too_often(login_id)
    try:
        login = logins.check(db, login_id, body.current_password)
    except logins.WrongPassword as exc:
        throttle.failed(login_id)
        # 403, not 401: they stay signed in after mistyping the current password.
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "The current password is not right."
        ) from exc
    logins.choose_password(
        db,
        login,
        body.current_password,
        body.new_password,
        actor=here.session.actor_name,
        keep=here.session.id,
    )
    db.commit()
