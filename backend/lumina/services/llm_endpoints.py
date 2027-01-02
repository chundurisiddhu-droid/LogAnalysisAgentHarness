"""LLM endpoints: where LUMINA reaches the models, managed by the LUMINA Admin (M-1, F-64).

Each model belongs to one (``services/llm_models.py``). When an endpoint fails, only its models
stop: LUMINA never goes to another one by itself, because that decides where logs and code are sent.
How a model finds its endpoint: ``harness/endpoints.py``.
"""

import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from lumina import audit, secret_box
from lumina.config import Settings
from lumina.errors import Conflict, Invalid, NotFound
from lumina.harness import llm
from lumina.harness.config import API_STYLES, DEPLOYMENT, EndpointConfig
from lumina.harness.endpoints import Endpoints, config_of
from lumina.identity import AdminContext
from lumina.models import AppSetting, LlmEndpoint, LlmModel, ModelProvider, StepTime
from lumina.schemas import LlmEndpointCreate, LlmEndpointTry, LlmEndpointUpdate, LlmModelTry
from lumina.services import health

FIELDS = (
    "name",
    "api_style",
    "base_url",
    "api_version",
    "cost_field",
    "cost_header",
    "verify_tls",
    "ca_bundle",
    "timeout_seconds",
    "extra_headers",
)
# When one of these or the key changes, what the last test said is out of date.
REACHES = ("api_style", "base_url", "api_version", "verify_tls", "ca_bundle", "extra_headers")
# What LUMINA puts behind the address itself. People copy it along.
NOT_PART = {
    "azure": (),
    "openai": ("/chat/completions",),
    "anthropic": ("/v1/messages", "/v1"),
}
OLD_PROXY = "llm_proxy"  # the setting until 0.47, which that release would still read
AT_ONCE = 5  # models of an endpoint that are tested at the same time


def list_endpoints(db: Session) -> list[LlmEndpoint]:
    return list(db.scalars(select(LlmEndpoint).order_by(func.lower(LlmEndpoint.name))))


def get_endpoint(db: Session, endpoint_id: uuid.UUID) -> LlmEndpoint:
    endpoint = db.get(LlmEndpoint, endpoint_id)
    if endpoint is None:
        raise NotFound("Endpoint not found.")
    return endpoint


def models_by_endpoint(db: Session) -> dict[uuid.UUID, list[LlmModel]]:
    """The models that belong to each endpoint, also those that are switched off."""
    found: dict[uuid.UUID, list[LlmModel]] = {}
    for model in db.scalars(
        select(LlmModel)
        .where(LlmModel.endpoint_id.is_not(None))
        .order_by(func.lower(LlmModel.name))
    ):
        assert model.endpoint_id is not None
        found.setdefault(model.endpoint_id, []).append(model)
    return found


def choose(db: Session, endpoint_id: uuid.UUID | None) -> LlmEndpoint:
    """The endpoint that a model is about to use. Nobody has to choose while there is only one."""
    if endpoint_id is not None:
        # Locked, so that nobody deletes it at the same moment.
        endpoint = db.get(LlmEndpoint, endpoint_id, with_for_update={"read": True})
        if endpoint is None:
            raise Invalid("That endpoint doesn't exist any more. Choose another one.")
        return endpoint
    some = list(db.scalars(select(LlmEndpoint).limit(2).with_for_update(read=True)))
    if not some:
        raise Invalid("Add an endpoint first, under Models, Endpoints. The model is called there.")
    if len(some) > 1:
        raise Invalid("Choose the endpoint that the model is called at.")
    return some[0]


# -- add, change, delete -------------------------------------------------------------------
def _snapshot(endpoint: LlmEndpoint) -> dict[str, Any]:
    """For the audit log: everything but the key."""
    return {
        **{key: getattr(endpoint, key) for key in FIELDS},
        "has_key": endpoint.has_key,
    }


def _clean(values: dict[str, Any]) -> None:
    """Check and tidy what somebody typed."""
    if values["api_style"] not in API_STYLES:
        raise Invalid(f"API style: one of {', '.join(API_STYLES)}.")
    url = values["base_url"].strip().rstrip("/")
    if values["api_style"] == "azure":
        url = url.partition("/openai/deployments/")[0]
    for ending in NOT_PART[values["api_style"]]:
        url = url.removesuffix(ending).rstrip("/")
    if not url.startswith(("https://", "http://")):
        raise Invalid("The address must start with https:// (or http://).")
    if "?" in url or "#" in url:
        raise Invalid("Leave out what comes after the ? or # in the address.")
    if set("{}") & set(url.replace(DEPLOYMENT, "")):
        raise Invalid(f"Only {DEPLOYMENT} can stand for a part of the address.")
    values["base_url"] = url
    if not 5 <= values["timeout_seconds"] <= 3600:
        raise Invalid("The timeout is between 5 and 3,600 seconds.")


def _save(db: Session, name: str) -> None:
    try:
        db.flush()
    except IntegrityError as exc:
        raise Conflict(f"An endpoint named “{name}” already exists.") from exc


def _record(
    db: Session,
    admin: AdminContext,
    action: str,
    endpoint: LlmEndpoint,
    summary: str,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> None:
    audit.record(
        db,
        actor=admin.actor,
        actor_role=admin.role,
        action=f"llm_endpoint.{action}",
        entity="llm_endpoint",
        entity_id=str(endpoint.id),
        summary=summary,
        before=before,
        after=after,
    )


def create_endpoint(
    db: Session, settings: Settings, body: LlmEndpointCreate, admin: AdminContext
) -> LlmEndpoint:
    values = body.model_dump(exclude={"key"})
    _clean(values)
    endpoint = LlmEndpoint(updated_by=admin.actor, **values)
    if body.key:
        endpoint.key_encrypted = secret_box.encrypt(settings.home, body.key)
    db.add(endpoint)
    _save(db, body.name)
    summary = f"Added the LLM endpoint {endpoint.name}"
    _record(db, admin, "create", endpoint, summary, after=_snapshot(endpoint))
    return endpoint


def update_endpoint(
    db: Session,
    settings: Settings,
    endpoint_id: uuid.UUID,
    body: LlmEndpointUpdate,
    admin: AdminContext,
) -> LlmEndpoint:
    """Change what ``body`` names, for all models of the endpoint."""
    endpoint = get_endpoint(db, endpoint_id)
    before = _snapshot(endpoint)
    values = {key: before[key] for key in FIELDS}
    values |= body.model_dump(exclude_unset=True, exclude={"key", "clear_key"})
    _clean(values)
    for key, value in values.items():
        setattr(endpoint, key, value)
    old_key, new_key = endpoint.key_encrypted, bool(body.key) and not body.clear_key
    if body.clear_key:
        endpoint.key_encrypted = None
    elif body.key:
        endpoint.key_encrypted = secret_box.encrypt(settings.home, body.key)
    after = _snapshot(endpoint)
    if after == before and not new_key:
        return endpoint
    endpoint.updated_by = admin.actor
    _save(db, after["name"])
    if endpoint.key_encrypted != old_key:
        _forget_old_key(db, old_key)
    if endpoint.key_encrypted != old_key or any(before[key] != after[key] for key in REACHES):
        _forget_test(db, endpoint.id)
    if new_key:
        after["key_changed"] = True
    summary = f"Changed the LLM endpoint {endpoint.name}"
    _record(db, admin, "update", endpoint, summary, before, after)
    return endpoint


def delete_endpoint(db: Session, endpoint_id: uuid.UUID, admin: AdminContext) -> None:
    """Delete an endpoint that no model belongs to any more."""
    # Locked, so that no model can choose it at the same moment (see ``choose``).
    endpoint = db.get(LlmEndpoint, endpoint_id, with_for_update=True)
    if endpoint is None:
        raise NotFound("Endpoint not found.")
    if users := models_by_endpoint(db).get(endpoint.id):
        names = ", ".join(m.name for m in users)
        raise Conflict(
            f"{endpoint.name} is used by {names}. Choose another endpoint for them first."
        )
    _forget_old_key(db, endpoint.key_encrypted)
    _forget_test(db, endpoint.id)
    summary = f"Deleted the LLM endpoint {endpoint.name}"
    _record(db, admin, "delete", endpoint, summary, before=_snapshot(endpoint))
    db.delete(endpoint)
    db.flush()


def _forget_old_key(db: Session, encrypted: str | None) -> None:
    """Migration 0036 left the setting of the one proxy in place, for a way back to 0.47. A key that
    is changed or removed must be gone there too."""
    row = db.get(AppSetting, OLD_PROXY)
    if encrypted and row is not None and row.value.get("key_encrypted") == encrypted:
        row.value = {**row.value, "key_encrypted": None}


# -- does it work --------------------------------------------------------------------------
TESTED = "llm_endpoint_test:"  # the key in app_settings, with the id of the endpoint behind it


@dataclass
class State:
    """Whether an endpoint answered the last time, in a test or when somebody worked with one of its
    models."""

    ok: bool
    at: datetime
    since: datetime  # when it began to be like this
    message: str = ""  # what the test said
    model: str = ""  # whose call in real work failed, and why: the HTTP status or the kind of error
    problem: str = ""


def states(db: Session, endpoints: list[LlmEndpoint]) -> dict[uuid.UUID, State]:
    """An endpoint that nobody tested or used in the last month is not in it."""
    rows = db.scalars(select(AppSetting).where(AppSetting.key.startswith(TESTED)))
    tests = {uuid.UUID(row.key.removeprefix(TESTED)): _tested(row.value) for row in rows}
    answered, failures = health.calls_of_models(db, datetime.now(UTC) - health.MONTH)
    users, out = models_by_endpoint(db), {}
    for endpoint in endpoints:
        names = [m.name for m in users.get(endpoint.id, [])]
        test = tests.get(endpoint.id)
        # Calls from before the last change say nothing about the endpoint as it is now.
        answers = [answered[n] for n in names if n in answered]
        last = max((at for at in answers if at > endpoint.updated_at), default=None)
        over = max(at for at in (endpoint.updated_at, last, test and test.at) if at is not None)
        failed = sorted((at, n, why) for n in names for at, why in failures.get(n, []) if at > over)
        if failed:
            at, model, problem = failed[-1]
            out[endpoint.id] = State(False, at, failed[0][0], model=model, problem=problem)
        elif test is not None and (last is None or last < test.at):
            out[endpoint.id] = test
        elif last is not None:
            since = test.since if test is not None and test.ok else last
            out[endpoint.id] = State(True, last, since)
    return out


def _tested(value: dict[str, Any]) -> State:
    at, since = (datetime.fromisoformat(value[key]) for key in ("at", "since"))
    return State(value["ok"], at, since, message=value["message"])


def _remember(db: Session, endpoint_id: uuid.UUID, ok: bool, message: str = "") -> None:
    now = datetime.now(UTC).isoformat()
    row = db.get(AppSetting, f"{TESTED}{endpoint_id}")
    was = row.value if row is not None else None
    since = was["since"] if was and was["ok"] == ok else now
    value = {"ok": ok, "message": message[:1000], "at": now, "since": since}
    if row is None:
        db.add(AppSetting(key=f"{TESTED}{endpoint_id}", value=value))
    else:
        row.value = value


def _forget_test(db: Session, endpoint_id: uuid.UUID) -> None:
    db.execute(delete(AppSetting).where(AppSetting.key == f"{TESTED}{endpoint_id}"))


# -- tests -----------------------------------------------------------------------------------
@dataclass
class Call:
    """One short request to a model, for a test."""

    model: LlmModel
    cfg: EndpointConfig
    key: str | None
    ok: bool = False
    message: str = ""
    problem: str | None = None  # None: nothing was sent
    ms: int = 0

    def run(self) -> "Call":
        started = time.monotonic()
        result = llm.test_model(self.model, self.cfg, self.key)
        self.ms = round((time.monotonic() - started) * 1000)
        self.ok, self.message = result["ok"], result["message"]
        self.problem = "" if self.ok else result.get("problem")
        return self

    def count(self, db: Session) -> None:
        """The Health page takes it as an answer of the model, or as a failure."""
        if self.problem is not None and self.model.id is not None:
            problem = self.problem[:40]
            db.add(StepTime(kind="model_test", name=self.model.name, ms=self.ms, problem=problem))


def _call(endpoints: Endpoints, model: LlmModel) -> Call:
    try:
        call = Call(model, *endpoints.of(model))
    except llm.EndpointNotReady as exc:
        return Call(model, EndpointConfig(), None, message=str(exc))
    return call.run()


def test_endpoint(
    db: Session,
    settings: Settings,
    endpoint_id: uuid.UUID,
    admin: AdminContext,
    deployment: str = "",
) -> tuple[bool, str]:
    """Ask each model of the endpoint that people can pick for one word, or only a deployment."""
    endpoint = get_endpoint(db, endpoint_id)
    endpoints = Endpoints(db, settings)
    if deployment:
        models = [_unsaved(deployment, endpoint_id=endpoint.id)]
    else:
        models = [m for m in models_by_endpoint(db).get(endpoint.id, []) if m.enabled]
    if not models:
        return False, (
            "No model that people can pick belongs to it yet. Add one, or try a deployment "
            "under Edit."
        )
    db.commit()  # no transaction stays open while the models think
    with ThreadPoolExecutor(AT_ONCE) as pool:
        calls = list(pool.map(lambda m: _call(endpoints, m), models))
    for call in calls:
        call.count(db)
    silent = [c for c in calls if not c.ok]
    if not silent:
        said = "Its model answered." if len(calls) == 1 else f"All {len(calls)} models answered."
    elif len(calls) == 1:
        said = f"{silent[0].model.name} didn't answer. {silent[0].message}"
    else:
        said = f"{len(calls) - len(silent)} of {len(calls)} models answered. " + " ".join(
            f"{c.model.name}: {c.message}" for c in silent
        )
    # One that answers shows that the endpoint works; the other ones have a problem of their own.
    _told(db, endpoint, len(silent) < len(calls), said)
    _said(db, admin, "llm_endpoint", endpoint.id, endpoint.name, not silent, said)
    return not silent, said


def _told(db: Session, endpoint: LlmEndpoint, ok: bool, message: str) -> None:
    """Remember what a test said, unless somebody changed or deleted the endpoint meanwhile."""
    before = endpoint.updated_at
    now = db.get(LlmEndpoint, endpoint.id, populate_existing=True)
    if now is not None and now.updated_at == before:
        _remember(db, now.id, ok, message)


def try_endpoint(
    db: Session, settings: Settings, body: LlmEndpointTry, admin: AdminContext
) -> tuple[bool, str]:
    """The same for what somebody has typed and not saved yet, with a deployment. Without a key, the
    stored one of the endpoint ``id`` is used."""
    values = body.model_dump(exclude={"id", "key", "deployment"})
    _clean(values)
    key = body.key
    if not key and body.id is not None:
        stored = get_endpoint(db, body.id).key_encrypted
        try:
            key = secret_box.decrypt(settings.home, stored) if stored else None
        except secret_box.SecretUnreadable as exc:
            return False, str(exc)
    if not key:
        return False, "Enter the key first."
    model = _unsaved(body.deployment)
    name = values.pop("name") or "a new endpoint"
    cfg = config_of(LlmEndpoint(**values))
    db.commit()
    call = Call(model, cfg, key).run()
    named = f"{body.deployment} on {name}"
    _said(db, admin, "llm_endpoint", body.id or "new", named, call.ok, call.message)
    return call.ok, call.message


def test_model(
    db: Session, settings: Settings, model: LlmModel, admin: AdminContext
) -> tuple[bool, str]:
    """Send one short request to a model. Says whether it answered, and what it said."""
    call = _ask(db, settings, model)
    call.count(db)
    _said(db, admin, "model", model.id, model.name, call.ok, call.message)
    return call.ok, call.message


def try_model(
    db: Session, settings: Settings, body: LlmModelTry, admin: AdminContext
) -> tuple[bool, str]:
    """The same for an endpoint, a deployment and an effort level that may not be saved yet."""
    values = body.model_dump()
    on = ""
    if body.provider == ModelProvider.proxy:
        endpoint = choose(db, body.endpoint_id)
        values["endpoint_id"], on = endpoint.id, f" on {endpoint.name}"
    model = _unsaved(**values)
    call = _ask(db, settings, model)
    named = f"{body.deployment}{on} with {body.effort or 'its default'} effort"
    _said(db, admin, "model", body.deployment[:64], named, call.ok, call.message)
    return call.ok, call.message


def _unsaved(deployment: str, **values: Any) -> LlmModel:
    """A model that exists only for a test."""
    values = {"provider": ModelProvider.proxy, "effort": "", **values}
    return LlmModel(name=deployment, deployment=deployment, context_window=400_000, **values)


def _ask(db: Session, settings: Settings, model: LlmModel) -> Call:
    endpoints = Endpoints(db, settings)
    endpoint = db.get(LlmEndpoint, model.endpoint_id) if model.endpoint_id else None
    db.commit()
    call = _call(endpoints, model)
    if call.ok and endpoint is not None:
        # That a model didn't answer can be its own fault, for example a wrong deployment.
        _told(db, endpoint, True, call.message)
    return call


def _said(
    db: Session, admin: AdminContext, what: str, entity_id: Any, named: str, ok: bool, message: str
) -> None:
    audit.record(
        db,
        actor=admin.actor,
        actor_role=admin.role,
        action=f"{what}.test",
        entity=what,
        entity_id=str(entity_id),
        summary=f"Tested {named}: {'ok' if ok else 'failed'}",
        after={"ok": ok, "message": message},
    )
