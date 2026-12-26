"""Settings of the agent harness that the LUMINA Admin changes: the LLM proxy, output sizes,
the decision model.

They live in ``app_settings`` (so every release sees them) and every change is audited.
The proxy's key is encrypted with ``config/secret.key``, never returned, never audited.
"""

from dataclasses import asdict, dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from lumina import audit, secret_box
from lumina.config import Settings
from lumina.errors import Invalid
from lumina.models import AppSetting

PROXY_KEY = "llm_proxy"
HARNESS_KEY = "harness"
DECISION_KEY = "decision_model"

API_STYLES = ("azure", "openai")


@dataclass
class ProxyConfig:
    """How LUMINA reaches the company's LLM proxy (M-1, F-26).

    ``azure``: Azure OpenAI style, ``{base_url}/openai/deployments/{deployment}/chat/
    completions?api-version=...`` with an ``api-key`` header. ``openai``: OpenAI style,
    ``{base_url}/chat/completions`` with ``Authorization: Bearer`` and the deployment as
    the model name. Which one the proxy is, and where it puts the cost of a call, is
    confirmed with the sample request (F-26); both are settings until then.
    """

    api_style: str = "azure"
    base_url: str = ""
    api_version: str = "2024-10-21"
    key_encrypted: str | None = None
    # Where the proxy reports the cost of a call: a field of the response's "usage"
    # (or the response itself), and/or a response header. Empty = not looked for.
    cost_field: str = "cost"
    cost_header: str = ""
    verify_tls: bool = True
    ca_bundle: str = ""
    timeout_seconds: int = 300
    extra_headers: dict[str, str] = field(default_factory=dict)

    def public(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("key_encrypted")
        data["has_key"] = self.key_encrypted is not None
        return data


@dataclass
class HarnessConfig:
    """Tool results over ``large_output_tokens`` go to a file; the agent sees a preview of
    about ``preview_tokens`` (H-6, Siddhu 18 Dec: 5,000 and 3,000). After the soft context
    limit the agent gets ``grace_calls`` model calls to save its notes before LUMINA
    compacts anyway (docs/09, phase 6)."""

    large_output_tokens: int = 5000
    preview_tokens: int = 3000
    grace_calls: int = 5

    def check(self) -> None:
        if not 1000 <= self.large_output_tokens <= 50_000:
            raise Invalid("The size limit for tool results is between 1,000 and 50,000 tokens.")
        if not 500 <= self.preview_tokens < self.large_output_tokens:
            raise Invalid("The preview must be at least 500 tokens and below the size limit.")
        if not 1 <= self.grace_calls <= 20:
            raise Invalid("The calls to save notes before compaction are between 1 and 20.")


# Tools whose results the decision model may check: the ones that return raw material the
# agent has to sift. "scripts" stands for run_python and every approved project script.
CHECKABLE_TOOLS = (
    "log_search",
    "log_slice",
    "error_groups",
    "grep",
    "graph_explore",
    "graph_log_lines",
    "graph_search",
    "graph_neighbors",
    "graph_tree",
    "graph_community",
    "scripts",
)
DECISION_MODES = ("off", "watch", "on")


@dataclass
class DecisionConfig:
    """The decision model (Siddhu, 22 Dec): a second, small model reads a tool result before
    the agent does. ``watch``: LUMINA records its answer and the agent still gets everything.
    ``on``: a result with nothing relevant reaches the agent as a short note. Every project
    follows ``default_mode`` unless the LUMINA Admin sets its own; hiding (``on``) is only
    ever set per project. Without a model nothing is checked."""

    model_id: str | None = None
    default_mode: str = "watch"  # off | watch
    min_tokens: int = 1000  # smaller results always go through unchecked
    max_tokens: int = 100_000  # bigger ones too: the agent gets their preview
    timeout_seconds: int = 20
    tools: list[str] = field(default_factory=lambda: list(CHECKABLE_TOOLS))

    def check(self) -> None:
        if self.default_mode not in ("off", "watch"):
            raise Invalid("The default is off or watch. Hiding is turned on per project.")
        if not 100 <= self.min_tokens <= 50_000:
            raise Invalid("Results are checked from a size between 100 and 50,000 tokens.")
        if not self.min_tokens < self.max_tokens <= 1_000_000:
            raise Invalid(
                "The largest result to check is above the smallest, and at most 1,000,000 tokens."
            )
        if not 3 <= self.timeout_seconds <= 300:
            raise Invalid("The time limit for a check is between 3 and 300 seconds.")
        unknown = [t for t in self.tools if t not in CHECKABLE_TOOLS]
        if unknown:
            raise Invalid(f"These tools can't be checked: {', '.join(unknown)}.")


def _get(db: Session, key: str) -> dict[str, Any]:
    row = db.get(AppSetting, key)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


def _put(db: Session, key: str, value: dict[str, Any]) -> None:
    row = db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value


def get_proxy(db: Session) -> ProxyConfig:
    data = _get(db, PROXY_KEY)
    known = {k: v for k, v in data.items() if k in ProxyConfig.__dataclass_fields__}
    return ProxyConfig(**known)


def proxy_key(settings: Settings, cfg: ProxyConfig) -> str | None:
    if cfg.key_encrypted is None:
        return None
    return secret_box.decrypt(settings.home, cfg.key_encrypted)


def save_proxy(
    db: Session,
    settings: Settings,
    values: dict[str, Any],
    key: str | None,
    clear_key: bool,
    actor: str,
    role: str,
) -> ProxyConfig:
    current = get_proxy(db)
    before = current.public()
    data = asdict(current)
    data.update({k: v for k, v in values.items() if k in ProxyConfig.__dataclass_fields__})
    cfg = ProxyConfig(**data)
    if cfg.api_style not in API_STYLES:
        raise Invalid("API style is azure or openai.")
    cfg.base_url = cfg.base_url.strip().rstrip("/")
    if cfg.base_url and not cfg.base_url.startswith(("https://", "http://")):
        raise Invalid("The proxy address must start with https:// (or http://).")
    if not 5 <= cfg.timeout_seconds <= 3600:
        raise Invalid("The timeout is between 5 and 3,600 seconds.")
    if clear_key:
        cfg.key_encrypted = None
    elif key:
        cfg.key_encrypted = secret_box.encrypt(settings.home, key)
    _put(db, PROXY_KEY, asdict(cfg))
    after = cfg.public()
    if key and not clear_key:
        after["key_changed"] = True
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="llm_proxy.update",
        entity="settings",
        entity_id=PROXY_KEY,
        summary="LLM proxy settings changed",
        before=before,
        after=after,
    )
    db.commit()
    return cfg


def get_harness(db: Session) -> HarnessConfig:
    data = _get(db, HARNESS_KEY)
    known = {k: int(v) for k, v in data.items() if k in HarnessConfig.__dataclass_fields__}
    return HarnessConfig(**known)


def save_harness(db: Session, values: dict[str, Any], actor: str, role: str) -> HarnessConfig:
    before = asdict(get_harness(db))
    cfg = HarnessConfig(**{**before, **values})
    cfg.check()
    _put(db, HARNESS_KEY, asdict(cfg))
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="harness.update",
        entity="settings",
        entity_id=HARNESS_KEY,
        summary="Agent harness settings changed",
        before=before,
        after=asdict(cfg),
    )
    db.commit()
    return cfg


def get_decision(db: Session) -> DecisionConfig:
    data = _get(db, DECISION_KEY)
    known = {k: v for k, v in data.items() if k in DecisionConfig.__dataclass_fields__}
    cfg = DecisionConfig(**known)
    cfg.tools = [t for t in cfg.tools if t in CHECKABLE_TOOLS]
    return cfg


def save_decision(db: Session, values: dict[str, Any], actor: str, role: str) -> DecisionConfig:
    before = asdict(get_decision(db))
    cfg = DecisionConfig(**{**before, **values})
    cfg.tools = [t for t in CHECKABLE_TOOLS if t in cfg.tools] + [
        t for t in cfg.tools if t not in CHECKABLE_TOOLS
    ]
    cfg.check()
    _put(db, DECISION_KEY, asdict(cfg))
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="decision_model.update",
        entity="settings",
        entity_id=DECISION_KEY,
        summary="Decision model settings changed",
        before=before,
        after=asdict(cfg),
    )
    db.commit()
    return cfg
