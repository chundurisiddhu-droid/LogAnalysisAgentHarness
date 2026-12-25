"""Chat models: the company's LLM proxy, and the demo model.

All model calls go through the proxy (M-1, F-26): Azure OpenAI style or OpenAI style,
with tool calling. Tokens come from each response's usage. The proxy also returns the
cost of each call; where it puts it (a field of the body or a header) is a setting until
the sample request arrives, so the HTTP client reads every response once and keeps the
cost for the harness (:func:`take_cost`).

Every LUMINA model reports the provider ``lumina``, so Deep Agents applies LUMINA's own
harness profile (no shell tool, no general-purpose sub-agent yet) to all of them.
"""

import json
import threading
from dataclasses import replace
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_openai import AzureChatOpenAI, ChatOpenAI

from lumina.harness.config import ProxyConfig
from lumina.models import LlmModel, ModelProvider

PROVIDER = "lumina"

_last = threading.local()


def _reset_cost() -> None:
    _last.cost = None


def take_cost() -> Decimal | None:
    """The cost the proxy reported for the last call made in this thread."""
    cost = getattr(_last, "cost", None)
    _last.cost = None
    return cost


def _to_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def find_cost(
    body: Any, headers: httpx.Headers | dict[str, str], cfg: ProxyConfig
) -> Decimal | None:
    """The cost of a call: from the configured header, else from the configured field
    (looked up in ``usage`` first, then at the top of the response; dots for nesting)."""
    if cfg.cost_header:
        value = (
            headers.get(cfg.cost_header)
            if isinstance(headers, httpx.Headers)
            else next((v for k, v in headers.items() if k.lower() == cfg.cost_header.lower()), None)
        )
        found = _to_decimal(value)
        if found is not None:
            return found
    if cfg.cost_field and isinstance(body, dict):
        for root in (body.get("usage"), body):
            node: Any = root
            for part in cfg.cost_field.split("."):
                node = node.get(part) if isinstance(node, dict) else None
            found = _to_decimal(node)
            if found is not None:
                return found
    return None


def _cost_hook(cfg: ProxyConfig):  # noqa: ANN202
    def on_response(response: httpx.Response) -> None:
        if response.status_code >= 400:
            return
        try:
            response.read()
            body = json.loads(response.content) if response.content else None
        except (ValueError, httpx.HTTPError):
            body = None
        _last.cost = find_cost(body, response.headers, cfg)

    return on_response


class _LuminaProvider:
    def _get_ls_params(self, stop: list[str] | None = None, **kwargs: Any) -> Any:
        params = super()._get_ls_params(stop=stop, **kwargs)  # type: ignore[misc]
        params["ls_provider"] = PROVIDER
        return params


class ProxyChatOpenAI(_LuminaProvider, ChatOpenAI):
    pass


class ProxyAzureChatOpenAI(_LuminaProvider, AzureChatOpenAI):
    pass


class ProxyNotConfigured(RuntimeError):
    pass


def http_client(cfg: ProxyConfig, transport: httpx.BaseTransport | None = None) -> httpx.Client:
    verify: Any = cfg.ca_bundle or cfg.verify_tls
    return httpx.Client(
        verify=verify,
        timeout=cfg.timeout_seconds,
        transport=transport,
        event_hooks={"response": [_cost_hook(cfg)]},
    )


# Tests replace this to talk to a fake proxy.
transport: httpx.BaseTransport | None = None


def proxy_model(
    model: LlmModel, cfg: ProxyConfig, key: str | None, retries: int = 2
) -> BaseChatModel:
    if not cfg.base_url:
        raise ProxyNotConfigured(
            "The LLM proxy is not set up yet. The LUMINA Admin sets it under Models and limits."
        )
    if not key:
        raise ProxyNotConfigured("The LLM proxy has no key yet. The LUMINA Admin sets it.")
    client = http_client(cfg, transport)
    common: dict[str, Any] = {
        "api_key": key,
        "http_client": client,
        "timeout": cfg.timeout_seconds,
        "max_retries": retries,
        "default_headers": dict(cfg.extra_headers) or None,
    }
    if cfg.api_style == "azure":
        chat: BaseChatModel = ProxyAzureChatOpenAI(
            azure_endpoint=cfg.base_url,
            azure_deployment=model.deployment,
            api_version=cfg.api_version,
            model=model.deployment,
            **common,
        )
    else:
        chat = ProxyChatOpenAI(
            base_url=cfg.base_url,
            model=model.deployment,
            use_responses_api=False,
            **common,
        )
    chat.profile = {"max_input_tokens": model.context_window}
    return chat


def make_model(model: LlmModel, cfg: ProxyConfig, key: str | None) -> BaseChatModel:
    if model.provider == ModelProvider.demo:
        from lumina.harness.demo_model import SLOW_SECONDS, DemoModel  # noqa: PLC0415

        slow = "slow" in model.deployment.lower()
        demo = DemoModel(model_name=model.name, seconds=SLOW_SECONDS if slow else 0)
        demo.profile = {"max_input_tokens": model.context_window}
        return demo
    return proxy_model(model, cfg, key)


def make_decision_model(
    model: LlmModel, cfg: ProxyConfig, key: str | None, timeout: int
) -> BaseChatModel:
    """The decision model: one try with a short time limit, because the agent waits for it
    and a check that fails only means that the result goes through."""
    if model.provider == ModelProvider.demo:
        from lumina.harness.demo_model import DemoDecisionModel  # noqa: PLC0415

        return DemoDecisionModel(model_name=model.name)
    return proxy_model(model, replace(cfg, timeout_seconds=timeout), key, retries=0)


def test_model(model: LlmModel, cfg: ProxyConfig, key: str | None) -> dict[str, Any]:
    """Send one tiny request through the proxy: is it reachable, and what does it report?"""
    if model.provider == ModelProvider.demo:
        return {"ok": True, "message": "Demo model: scripted steps, no LLM involved."}
    try:
        chat = proxy_model(model, cfg, key)
        _reset_cost()
        reply = chat.invoke("Reply with the single word OK.")
    except ProxyNotConfigured as exc:
        return {"ok": False, "message": str(exc)}
    except Exception as exc:  # the proxy's own error text is the useful part
        return {"ok": False, "message": f"The proxy call failed: {exc}"[:600]}
    usage = getattr(reply, "usage_metadata", None) or {}
    cost = take_cost()
    parts = [f"{model.name} answered: {str(reply.content)[:60]!r}."]
    if usage:
        parts.append(
            f"Tokens: {usage.get('input_tokens', 0)} in, {usage.get('output_tokens', 0)} out."
        )
    parts.append(
        f"Cost reported: {cost}."
        if cost is not None
        else "No cost found in the response (check the cost field or header setting)."
    )
    return {"ok": True, "message": " ".join(parts)}
