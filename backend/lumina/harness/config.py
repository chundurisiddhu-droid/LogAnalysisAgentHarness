"""Settings of the agent harness that the LUMINA Admin changes: output sizes, the decision model.
They live in ``app_settings`` (so every release sees them) and every change is audited.

Also how a model's endpoint is reached (:class:`EndpointConfig`). Those are rows of their own:
``services/llm_endpoints.py``.
"""

from dataclasses import asdict, dataclass, field
from typing import Any
from urllib.parse import quote

from sqlalchemy.orm import Session

from lumina import audit
from lumina.errors import Invalid
from lumina.models import AppSetting

HARNESS_KEY = "harness"
DECISION_KEY = "decision_model"

API_STYLES = ("azure", "openai", "anthropic")
# In an address, where a gateway wants the name of the deployment.
DEPLOYMENT = "{deployment}"
# Ends what LUMINA says when a model can't be called before an admin has done something. The Health
# page knows such a failure by it (services/work_times.py).
SET_UP = "A LUMINA Admin sets it up under Models, Endpoints."


@dataclass
class EndpointConfig:
    """How LUMINA reaches an LLM endpoint (M-1, F-26, F-64), without its key.

    ``azure``: Azure OpenAI style, ``{base_url}/openai/deployments/{deployment}/chat/
    completions?api-version=...`` with an ``api-key`` header; without ``api_version``, nothing
    follows after ``completions``. ``openai``: OpenAI style, ``{base_url}/chat/completions`` with
    ``Authorization: Bearer`` and the deployment as the model name; Gemini and others are offered
    that way too. ``anthropic``: Anthropic's Messages API, ``{base_url}/v1/messages`` with an
    ``x-api-key`` header and the deployment as the model name.

    ``base_url`` may have ``{deployment}`` in it, for a gateway with an address for each model.
    """

    api_style: str = "azure"
    base_url: str = ""
    api_version: str = "2024-10-21"
    # Where the endpoint reports the cost of a call: a field of the response's "usage"
    # (or the response itself), and/or a response header. Empty = not looked for.
    cost_field: str = "cost"
    cost_header: str = ""
    verify_tls: bool = True
    ca_bundle: str = ""
    timeout_seconds: int = 300
    extra_headers: dict[str, str] = field(default_factory=dict)

    def address(self, deployment: str) -> str:
        """``base_url`` for this deployment."""
        return self.base_url.replace(DEPLOYMENT, quote(deployment, safe="/:@"))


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
