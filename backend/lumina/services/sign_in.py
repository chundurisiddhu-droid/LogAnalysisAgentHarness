"""Company sign-in (SSO, docs/15 F-37): its settings, signing in and out, who is signed in.

The LUMINA Admin sets it to one of three positions. ``off``: people type a name. ``test``: they
still do, and the LUMINA Admin can try the company sign-in. ``on``: everyone signs in with their
company account, and the name comes from there; typed names count for nothing.

A browser gets two cookies. One lasts ten minutes and carries a started sign-in to the company
and back, sealed, so that nothing is stored for someone who never comes back. The other says who
is signed in; the database keeps only its SHA-256.
"""

import hashlib
import json
import logging
import secrets
import uuid
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import quote, urlsplit

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from lumina import audit, oidc, secret_box
from lumina.config import Settings
from lumina.errors import Conflict, Invalid
from lumina.models import AppSetting, Person, SignIn
from lumina.security import new_token, token_hash
from lumina.services import people
from lumina.services.people import SIGN_IN_KEY

log = logging.getLogger(__name__)

TEST_KEY = "sign_in_test"
MODES = ("off", "test", "on")
CALLBACK_PATH = "/api/v1/auth/callback"
SIGNED_OUT_PATH = "/signed-out"
ADMIN_PATH = "/admin/sign-in"
# "__Host-": the browser takes them only over HTTPS and sends them only to this very host.
COOKIE = "__Host-lumina"
ATTEMPT_COOKIE = "__Host-lumina-try-"
ATTEMPT_SECONDS = 600
WARN_DAYS = 30  # before the client secret or certificate expires
MAX_NAME = 80


@dataclass
class SignInConfig:
    mode: str = "off"
    on_since: str = ""  # when it was switched on the last time
    # LUMINA's own address, as people open it. The sign-in service sends them back to it.
    address: str = ""
    issuer: str = ""
    client_id: str = ""
    # A client secret, or a private key with its certificate (PEM).
    credential_encrypted: str | None = None
    credential_kind: str = ""  # "", secret, certificate
    credential_expires_on: str = ""  # YYYY-MM-DD; read from the certificate, typed for a secret
    name_field: str = "name"
    scopes: str = "openid profile email"
    hours: int = 12
    ca_bundle: str = ""

    def public(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("credential_encrypted")
        return data

    def fingerprint(self) -> str:
        """Changes with every value that a sign-in depends on: a test counts only for the
        values it was made with."""
        parts = (
            self.address,
            self.issuer,
            self.client_id,
            self.credential_encrypted,
            self.name_field,
            self.scopes,
            self.ca_bundle,
        )
        return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


# --- Settings --------------------------------------------------------------------------------


def _get(db: Session, key: str) -> dict[str, Any]:
    row = db.get(AppSetting, key)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


def _put(db: Session, key: str, value: dict[str, Any]) -> None:
    row = db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value


def get_config(db: Session) -> SignInConfig:
    data = _get(db, SIGN_IN_KEY)
    return SignInConfig(**{k: v for k, v in data.items() if k in SignInConfig.__annotations__})


def _clean_address(address: str) -> str:
    address = address.strip().rstrip("/")
    if not address:
        return ""
    parts = urlsplit(address)
    if not oidc.is_secure(address):
        raise Invalid(
            "LUMINA's address must start with https://. Without it, others on the network could "
            "take over a sign-in."
        )
    if parts.path or parts.query or parts.fragment or parts.username:
        raise Invalid(
            "LUMINA's address is only https:// and the name, like https://lumina.example.com."
        )
    return f"{parts.scheme}://{parts.netloc.lower()}"


def _clean_issuer(issuer: str) -> str:
    issuer = issuer.strip()
    if issuer.endswith(oidc.DISCOVERY):  # the address of the settings page was pasted
        issuer = issuer[: -len(oidc.DISCOVERY)]
    if issuer and not oidc.is_secure(issuer):
        raise Invalid("The issuer is the address of the company's sign-in service, with https://.")
    if len(issuer) > 500:
        raise Invalid("The issuer has at most 500 characters.")
    return issuer


def _check(cfg: SignInConfig) -> None:
    if not 1 <= cfg.hours <= 168:
        raise Invalid("A sign-in lasts between 1 and 168 hours.")
    if "openid" not in cfg.scopes.split():
        raise Invalid("The scopes must contain openid.")
    if not cfg.name_field.strip():
        raise Invalid("Name the field that holds a person's name. It is usually name.")
    if cfg.credential_expires_on:
        try:
            date.fromisoformat(cfg.credential_expires_on)
        except ValueError as exc:
            raise Invalid("The expiry date looks like 2027-06-30.") from exc


def save(
    db: Session,
    settings: Settings,
    values: dict[str, Any],
    credential: str | None,
    actor: str,
    role: str,
) -> SignInConfig:
    """Change the values that are given; the others stay. The mode has :func:`set_mode`."""
    current = get_config(db)
    before = current.public()
    changed = {
        k: v
        for k, v in values.items()
        if k in SignInConfig.__annotations__ and k not in ("mode", "on_since")
    }
    cfg = SignInConfig(**{**asdict(current), **changed})
    cfg.address = _clean_address(cfg.address)
    cfg.issuer = _clean_issuer(cfg.issuer)
    for name in ("client_id", "name_field", "ca_bundle"):
        setattr(cfg, name, getattr(cfg, name).strip())
    cfg.scopes = " ".join(cfg.scopes.split())
    if credential and credential.strip():
        credential = credential.strip()
        cfg.credential_kind = "secret"
        if oidc.is_certificate(credential):
            try:
                certificate = oidc.read_certificate(credential)
            except ValueError as exc:
                raise Invalid(str(exc)) from exc
            cfg.credential_kind = "certificate"
            cfg.credential_expires_on = certificate.expires_on.isoformat()
        elif "credential_expires_on" not in values:
            cfg.credential_expires_on = ""  # the old one's date says nothing about the new one
        cfg.credential_encrypted = secret_box.encrypt(settings.home, credential)
    _check(cfg)
    if current.mode == "on" and (cfg.address, cfg.issuer, cfg.client_id) != (
        current.address,
        current.issuer,
        current.client_id,
    ):
        raise Conflict(
            "Company sign-in is on. Set it to Test before you change the address, the issuer or "
            "the client ID: a mistake there would lock everyone out."
        )
    _put(db, SIGN_IN_KEY, asdict(cfg))
    oidc.forget()
    after = cfg.public()
    if credential:
        after["credential_changed"] = True
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="sign_in.update",
        entity="settings",
        entity_id=SIGN_IN_KEY,
        summary="Company sign-in settings changed",
        before=before,
        after=after,
    )
    return cfg


def last_test(db: Session, cfg: SignInConfig) -> dict[str, Any] | None:
    test = _get(db, TEST_KEY)
    if not test:
        return None
    test["current"] = test.pop("fingerprint", "") == cfg.fingerprint()
    test["is_admin"] = test.get("person_id") in [str(p.id) for p in people.admins(db, cfg.issuer)]
    return test


def missing(db: Session, cfg: SignInConfig, mode: str) -> list[str]:
    """What has to be done before the mode can be set."""
    if mode == "off":
        return []
    todo = []
    if not cfg.address:
        todo.append("Enter LUMINA's address.")
    if not cfg.issuer:
        todo.append("Enter the issuer.")
    if not cfg.client_id:
        todo.append("Enter the client ID.")
    if not cfg.credential_encrypted:
        todo.append("Enter the client secret or the certificate.")
    if mode == "on" and not todo:
        test = last_test(db, cfg)
        if test is None or not test["ok"] or not test["current"]:
            todo.append("Try the sign-in with the values as they are now. It must work once.")
        elif not people.admins(db, cfg.issuer):
            todo.append("Make at least one person LUMINA Admin, on the page People.")
    return todo


def set_mode(db: Session, mode: str, actor: str, role: str) -> SignInConfig:
    if mode not in MODES:
        raise Invalid("Company sign-in is off, test or on.")
    cfg = get_config(db)
    todo = missing(db, cfg, mode)
    if todo:
        raise Conflict(" ".join(todo))
    if mode == cfg.mode:
        return cfg
    before, cfg.mode = cfg.mode, mode
    if mode == "on":
        cfg.on_since = datetime.now(UTC).isoformat()
    _put(db, SIGN_IN_KEY, asdict(cfg))
    if before == "on":
        # Whoever comes back after it was off signs in again.
        now = datetime.now(UTC)
        db.execute(update(SignIn).where(SignIn.ended_at.is_(None)).values(ended_at=now))
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="sign_in.mode",
        entity="settings",
        entity_id=SIGN_IN_KEY,
        summary=f"Company sign-in set to {mode}",
        before={"mode": before},
        after={"mode": mode},
    )
    log.warning("Company sign-in was set from %s to %s.", before, mode)
    return cfg


def expires_in_days(cfg: SignInConfig) -> int | None:
    if not cfg.credential_expires_on:
        return None
    return (date.fromisoformat(cfg.credential_expires_on) - datetime.now(UTC).date()).days


def signed_in_now(db: Session) -> int:
    """How many people are signed in."""
    valid = (SignIn.ended_at.is_(None), SignIn.expires_at > datetime.now(UTC))
    return db.scalar(select(func.count(SignIn.person_id.distinct())).where(*valid)) or 0


def _client(settings: Settings, cfg: SignInConfig) -> oidc.Client:
    if not cfg.credential_encrypted:
        raise oidc.OidcError("failed", "The client secret or certificate is missing.")
    try:
        credential = secret_box.decrypt(settings.home, cfg.credential_encrypted)
    except secret_box.SecretUnreadable as exc:
        raise oidc.OidcError(
            "failed",
            "The stored client secret or certificate can't be read with config/secret.key. "
            "Enter it again.",
        ) from exc
    return oidc.Client(
        issuer=cfg.issuer,
        client_id=cfg.client_id,
        credential=credential,
        redirect_uri=cfg.address + CALLBACK_PATH,
        scopes=cfg.scopes,
        name_field=cfg.name_field,
        ca_bundle=cfg.ca_bundle,
    )


# --- Signing in ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Started:
    url: str  # the company's sign-in page
    cookie: str
    value: str


@dataclass(frozen=True)
class Finished:
    go_to: str  # a page of LUMINA
    token: str = ""  # for the cookie, when someone signed in
    seconds: int = 0


def own_page(path: str | None) -> str:
    """The page to open after signing in: one of LUMINA's own, never another site."""
    if not path or len(path) > 1000 or not path.startswith("/") or path.startswith(("//", "/api/")):
        return "/"
    if "\\" in path or any(ord(c) < 33 or ord(c) == 127 for c in path):
        return "/"
    return "/" if path.startswith(SIGNED_OUT_PATH) else path


def attempt_cookie(state: str) -> str:
    """Each started sign-in has its own cookie, so that several tabs can sign in at once."""
    return ATTEMPT_COOKIE + hashlib.sha256(state.encode()).hexdigest()[:12]


def begin(
    db: Session, settings: Settings, *, to: str | None = None, tested_by: str = ""
) -> Started:
    """Start a sign-in. With ``tested_by``, the LUMINA Admin only tries it."""
    cfg = get_config(db)
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    url = oidc.authorization_url(
        _client(settings, cfg), state=state, nonce=nonce, verifier=verifier
    )
    attempt = {
        "state": state,
        "nonce": nonce,
        "verifier": verifier,
        "to": own_page(to),
        "tested_by": tested_by,
    }
    sealed = secret_box.seal(settings.home, json.dumps(attempt))
    return Started(url=url, cookie=attempt_cookie(state), value=sealed)


def problem_page(reason: str, to: str = "/") -> str:
    back = f"&to={quote(to, safe='')}" if to != "/" else ""
    return f"{SIGNED_OUT_PATH}?problem={reason}{back}"


def finish(
    db: Session, settings: Settings, query: Mapping[str, str], cookies: Mapping[str, str]
) -> Finished:
    """The browser is back from the company's sign-in page."""
    state = query.get("state") or ""
    sealed = cookies.get(attempt_cookie(state), "")
    opened = secret_box.unseal(settings.home, sealed, ATTEMPT_SECONDS) if sealed else None
    attempt = json.loads(opened) if opened else {}
    if not state or attempt.get("state") != state:
        # Too slow, cookies blocked, or a link that somebody else's browser started.
        log.warning("A sign-in came back that this browser didn't start in the last 10 minutes.")
        return Finished(problem_page("expired"))

    cfg = get_config(db)
    tested_by = attempt["tested_by"]
    if cfg.mode != "on" and not (tested_by and cfg.mode == "test"):
        return Finished(ADMIN_PATH if tested_by else attempt["to"])
    try:
        account = _account(settings, cfg, query, attempt)
    except oidc.OidcError as exc:
        log.warning("A company sign-in failed (%s): %s", exc.reason, exc.message)
        if tested_by:
            _record_test(db, cfg, tested_by, ok=False, message=exc.message)
            return Finished(ADMIN_PATH)
        return Finished(problem_page(exc.reason, attempt["to"]))
    if tested_by:
        _record_test(db, cfg, tested_by, ok=True, message="", account=account)
        return Finished(ADMIN_PATH)
    return _sign_in(db, cfg, account, attempt["to"])


def _account(
    settings: Settings, cfg: SignInConfig, query: Mapping[str, str], attempt: dict[str, str]
) -> oidc.Account:
    if query.get("error"):
        said = f"{query['error']} {query.get('error_description') or ''}".strip()
        raise oidc.OidcError("refused", f"The sign-in service refused it: {said[:500]}")
    return oidc.redeem(
        _client(settings, cfg),
        code=query.get("code") or "",
        verifier=attempt["verifier"],
        nonce=attempt["nonce"],
        issuer=query.get("iss") or "",
    )


def _record_test(
    db: Session,
    cfg: SignInConfig,
    by: str,
    *,
    ok: bool,
    message: str,
    account: oidc.Account | None = None,
) -> None:
    result: dict[str, Any] = {
        "ok": ok,
        "message": message,
        "at": datetime.now(UTC).isoformat(),
        "by": by,
        "fingerprint": cfg.fingerprint(),
    }
    if account:
        result |= {
            "name": account.name[:MAX_NAME],
            "name_from": account.name_from,
            "email": account.email,
            "fields": list(account.fields),
            # So that they can be made LUMINA Admin before it is switched on.
            "person_id": str(_person(db, account).id),
        }
    _put(db, TEST_KEY, result)
    audit.record(
        db,
        actor=by,
        actor_role="lumina_admin",
        action="sign_in.test",
        entity="settings",
        entity_id=SIGN_IN_KEY,
        summary=f"Company sign-in tried: {'it works' if ok else 'it failed'}",
        after={"ok": ok, "message": message},
    )


def _person(db: Session, account: oidc.Account) -> Person:
    """The person behind a company account, with the name and e-mail address as they are now."""
    seen = {"name": account.name[:MAX_NAME], "email": account.email[:320]}
    # One statement, because someone may sign in for the first time in two tabs at once.
    row = insert(Person).values(
        id=uuid.uuid4(), issuer=account.issuer, subject=account.subject, **seen
    )
    return db.scalars(
        row.on_conflict_do_update(constraint="uq_people_issuer_subject", set_=seen).returning(
            Person
        ),
        execution_options={"populate_existing": True},
    ).one()


def _sign_in(db: Session, cfg: SignInConfig, account: oidc.Account, to: str) -> Finished:
    now = datetime.now(UTC)
    person = _person(db, account)
    if person.blocked_at is not None:
        log.warning("Person %s is blocked and tried to sign in.", person.id)
        return Finished(problem_page("blocked"))
    person.last_sign_in_at = now
    token = new_token()
    until = now + timedelta(hours=cfg.hours)
    db.add(SignIn(token_hash=token_hash(token), person_id=person.id, expires_at=until))
    log.info("Person %s signed in with their company account.", person.id)
    return Finished(to, token=token, seconds=cfg.hours * 3600)


# --- Who is signed in ------------------------------------------------------------------------


def current(db: Session, token: str | None) -> SignIn | None:
    """The sign-in behind a cookie, unless it ended or the person is blocked."""
    if not token:
        return None
    row = db.scalar(select(SignIn).where(SignIn.token_hash == token_hash(token)))
    if row is None or row.ended_at is not None or row.expires_at <= datetime.now(UTC):
        return None
    return None if row.person.blocked_at is not None else row


def sign_out(db: Session, settings: Settings, token: str | None) -> str:
    """End this browser's sign-in. Returns the address that ends the company's own sign-in too,
    or "" if there is none: people choose that, because it signs them out everywhere."""
    row = current(db, token)
    if row is not None:
        row.ended_at = datetime.now(UTC)
    cfg = get_config(db)
    if cfg.mode != "on":
        return ""
    try:
        return oidc.sign_out_url(_client(settings, cfg), cfg.address + SIGNED_OUT_PATH)
    except oidc.OidcError:
        return ""
