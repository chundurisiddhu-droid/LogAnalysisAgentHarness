"""Company sign-in (SSO): signing in and out, and its page in LUMINA Admin."""

from typing import Annotated, Any

from fastapi import APIRouter, Header, Request, Response, status
from fastapi.responses import RedirectResponse

from lumina import oidc
from lumina.api.logins import login_out, roles_out
from lumina.errors import Conflict, LuminaError
from lumina.identity import Admin, AppSettings, Db, OpenDb, bearer, require_web
from lumina.schemas import (
    SignedOut,
    SignInModeIn,
    SignInSettingsIn,
    SignInSettingsOut,
    SignInState,
    SignInTry,
)
from lumina.services import logins, people, sign_in

router = APIRouter(prefix="/api/v1/admin/company-sign-in", tags=["admin"])
# Not behind identity.caller: this is how people get in.
open_router = APIRouter(prefix="/api/v1/auth", tags=["sign-in"])


class SignInUnavailable(LuminaError):
    status_code = 502


def _cookie(response: Response, name: str, value: str, seconds: int) -> None:
    response.set_cookie(
        name, value, max_age=seconds, path="/", secure=True, httponly=True, samesite="lax"
    )


def _go(url: str) -> RedirectResponse:
    # Never from a cache: the next answer to the same address can be another one.
    return RedirectResponse(url, status.HTTP_302_FOUND, headers={"Cache-Control": "no-store"})


# --- For everyone ----------------------------------------------------------------------------


@open_router.get("/session", response_model=SignInState)
def session(
    request: Request,
    response: Response,
    db: OpenDb,
    authorization: Annotated[str | None, Header()] = None,
) -> SignInState:
    """Is company sign-in on, who is signed in in this browser, and what do they look after?"""
    response.headers["Cache-Control"] = "no-store"
    cfg = sign_in.get_config(db)
    state = SignInState(company=cfg.mode == "on")
    by_id = logins.current(db, bearer(authorization))
    if by_id is not None:
        state.login = login_out(db, by_id.login)
        state.login.expires_at = by_id.session.expires_at
    if state.company:
        state.address = cfg.address
        here = sign_in.current(db, request.cookies.get(sign_in.COOKIE))
        if here is not None:
            who = people.as_caller(db, here.person)
            state.name, state.email = who.name, here.person.email
            state.admin = people.is_admin(who)
            state.limited = who.only_projects is not None
            state.roles = roles_out(db, here.person.id)
            state.ends_at = here.expires_at
    if state.login is not None or state.name is not None:
        state.lumina_admins = logins.admin_names(db)
    return state


@open_router.get("/sign-in", status_code=status.HTTP_302_FOUND)
def start(db: OpenDb, settings: AppSettings, to: str = "/") -> RedirectResponse:
    """Off to the company's sign-in page, then back to the page ``to``."""
    page = sign_in.own_page(to)
    if sign_in.get_config(db).mode != "on":
        return _go(page)
    try:
        started = sign_in.begin(db, settings, to=page)
    except oidc.OidcError as exc:
        sign_in.log.warning("A company sign-in can't start (%s): %s", exc.reason, exc.message)
        return _go(sign_in.problem_page(exc.reason, page))
    answer = _go(started.url)
    _cookie(answer, started.cookie, started.value, sign_in.ATTEMPT_SECONDS)
    return answer


@open_router.get("/callback", status_code=status.HTTP_302_FOUND)
def callback(request: Request, db: OpenDb, settings: AppSettings) -> RedirectResponse:
    """The company's sign-in page sends the browser here."""
    done = sign_in.finish(db, settings, request.query_params, request.cookies)
    db.commit()
    answer = _go(done.go_to)
    if done.token:
        _cookie(answer, sign_in.COOKIE, done.token, done.seconds)
    attempt = sign_in.attempt_cookie(request.query_params.get("state") or "")
    if attempt in request.cookies:  # it works once
        _cookie(answer, attempt, "", 0)
    return answer


@open_router.post("/sign-out", response_model=SignedOut)
def sign_out(request: Request, response: Response, db: OpenDb, settings: AppSettings) -> SignedOut:
    """Sign out of LUMINA in this browser. The company's own sign-in goes on."""
    require_web(request)
    url = sign_in.sign_out(db, settings, request.cookies.get(sign_in.COOKIE))
    db.commit()
    _cookie(response, sign_in.COOKIE, "", 0)
    return SignedOut(company_url=url)


# --- LUMINA Admin ----------------------------------------------------------------------------


def _settings_out(db: Db) -> SignInSettingsOut:
    cfg = sign_in.get_config(db)
    days = sign_in.expires_in_days(cfg)
    values: dict[str, Any] = cfg.public()
    return SignInSettingsOut(
        **values,
        callback_path=sign_in.CALLBACK_PATH,
        signed_out_path=sign_in.SIGNED_OUT_PATH,
        expires_in_days=days,
        expires_soon=days is not None and days <= sign_in.WARN_DAYS,
        test=sign_in.last_test(db, cfg),
        missing={mode: sign_in.missing(db, cfg, mode) for mode in sign_in.MODES},
        signed_in=sign_in.signed_in_now(db),
    )


@router.get("", response_model=SignInSettingsOut)
def get_settings(_: Admin, db: Db) -> SignInSettingsOut:
    return _settings_out(db)


@router.put("", response_model=SignInSettingsOut)
def put_settings(
    body: SignInSettingsIn, admin: Admin, db: Db, settings: AppSettings
) -> SignInSettingsOut:
    values = body.model_dump(exclude={"credential"}, exclude_none=True)
    sign_in.save(db, settings, values, body.credential, admin.actor, admin.role)
    db.commit()
    return _settings_out(db)


@router.post("/mode", response_model=SignInSettingsOut)
def set_mode(body: SignInModeIn, admin: Admin, db: Db) -> SignInSettingsOut:
    sign_in.set_mode(db, body.mode, admin.actor, admin.role)
    db.commit()
    return _settings_out(db)


@router.post("/try", response_model=SignInTry)
def try_it(
    request: Request, response: Response, admin: Admin, db: Db, settings: AppSettings
) -> SignInTry:
    """The address of the company's sign-in page, to try the sign-in. The browser comes back to
    the page in LUMINA Admin, which shows what LUMINA was told. Nobody is signed in by it."""
    cfg = sign_in.get_config(db)
    if cfg.mode == "off":
        raise Conflict("Set company sign-in to Test first.")
    here = request.headers.get("origin")
    if here and here.lower() != cfg.address:
        raise Conflict(
            f"Open LUMINA at {cfg.address} to try the sign-in. You are at {here}, and the "
            "company's sign-in page sends people back to the first one."
        )
    try:
        started = sign_in.begin(db, settings, tested_by=admin.actor)
    except oidc.OidcError as exc:
        raise SignInUnavailable(exc.message) from exc
    _cookie(response, started.cookie, started.value, sign_in.ATTEMPT_SECONDS)
    return SignInTry(url=started.url)
