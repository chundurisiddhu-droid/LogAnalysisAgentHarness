"""At which LLM endpoint a model is called, and with which key (F-64).

An investigation can use models of several endpoints: the agent's, those of its sub-agents and the
decision model's. All endpoints are read at its start, because it then goes on without the database.
A key is decrypted only when a model needs it.
"""

import logging
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from lumina import secret_box
from lumina.config import Settings
from lumina.harness.config import SET_UP, EndpointConfig
from lumina.harness.llm import EndpointNotReady
from lumina.models import LlmEndpoint, LlmModel, ModelProvider

log = logging.getLogger("lumina.harness")


def config_of(endpoint: LlmEndpoint) -> EndpointConfig:
    return EndpointConfig(
        api_style=endpoint.api_style,
        base_url=endpoint.base_url,
        api_version=endpoint.api_version,
        cost_field=endpoint.cost_field,
        cost_header=endpoint.cost_header,
        verify_tls=endpoint.verify_tls,
        ca_bundle=endpoint.ca_bundle,
        timeout_seconds=endpoint.timeout_seconds,
        extra_headers=dict(endpoint.extra_headers or {}),
    )


class Endpoints:
    """All of them as they are now."""

    def __init__(self, db: Session, settings: Settings) -> None:
        self._home = settings.home
        self._all: dict[uuid.UUID, tuple[EndpointConfig, str | None]] = {
            e.id: (config_of(e), e.key_encrypted) for e in db.scalars(select(LlmEndpoint))
        }

    def of(self, model: LlmModel) -> tuple[EndpointConfig, str | None]:
        """What it takes to call the model. A demo model needs nothing."""
        if model.provider == ModelProvider.demo:
            return EndpointConfig(), None
        found = self._all.get(model.endpoint_id) if model.endpoint_id else None
        if found is None:
            raise EndpointNotReady(f"{model.name} has no endpoint yet. {SET_UP}")
        cfg, encrypted = found
        if encrypted is None:
            return cfg, None
        try:
            return cfg, secret_box.decrypt(self._home, encrypted)
        except secret_box.SecretUnreadable as exc:
            log.warning("The key for %s can't be read: %s", model.name, exc)
            raise EndpointNotReady(
                f"The key for {model.name} can't be read any more, so it has to be entered again. "
                f"{SET_UP}"
            ) from exc
