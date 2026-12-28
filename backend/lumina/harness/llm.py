"""Chat models: the company's LLM proxy, and the demo model.

All model calls go through the proxy (M-1, F-26): Azure OpenAI style or OpenAI style,
with tool calling. Tokens come from each response's usage. The proxy also returns the
cost of each call; where it puts it (a field of the body or a header) is a setting until
the sample request arrives, so the HTTP client reads every response once and keeps the
cost for the harness (:func:`take_cost`).

Calls go to the Chat Completions API. OpenAI's newer models take tools only over the Responses
API, so a model that says so is called there from then on (:class:`_LuminaProvider`).

Every LUMINA model reports the provider ``lumina``, so Deep Agents applies LUMINA's own
harness profile (no shell tool, no general-purpose sub-agent yet) to all of them.
"""

import json
import logging
import threading
from dataclasses import replace
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
import openai
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatResult
from langchain_openai import AzureChatOpenAI, ChatOpenAI
from pydantic import Field

from lumina.harness.config import ProxyConfig
from lumina.meter import LIMITED, meter
from lumina.models import LlmModel, ModelProvider

log = logging.getLogger("lumina.harness")

PROVIDER = "lumina"

_last = threading.local()

# What the error of a model that has to be called over the Responses API says: OpenAI's names the
# address, Azure's (for models that have nothing else) the operation.
NEEDS_RESPONSES = ("v1/responses", "operation does not work with the specified model")
# (address, deployment, effort) of the models that answered there, until LUMINA restarts.
_over_responses: set[tuple[str, str, str]] = set()


def _reset_cost() -> None:
    _last.cost = None


def take_cost() -> Decimal | None:
    """The cost the proxy reported for the last call made in this thread."""
    cost = getattr(_last, "cost", None)
    _last.cost = None
    return cost


def usage_of(message: AIMessage) -> tuple[int, int, int, int]:
    """Tokens in, those of them from the cache, tokens out, those of them for reasoning."""
    usage = message.usage_metadata or {}
    details_in = usage.get("input_token_details") or {}
    details_out = usage.get("output_token_details") or {}
    return (
        int(usage.get("input_tokens") or 0),
        int(details_in.get("cache_read") or 0),
        int(usage.get("output_tokens") or 0),
        int(details_out.get("reasoning") or 0),
    )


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


class ResponsesNotServed(RuntimeError):
    """The model needs the Responses API, and the proxy doesn't serve it."""


class _LuminaProvider:
    """LUMINA's provider name, and the way to the Responses API.

    Newer OpenAI models refuse tools over Chat Completions ("To use function tools, use
    /v1/responses"). Which ones do can't be told from the name of a deployment, so the model says
    it itself: the first call is refused, the same call goes to ``responses``, and the calls after
    it go there right away. All other models are called as before."""

    def _get_ls_params(self, stop: list[str] | None = None, **kwargs: Any) -> Any:
        params = super()._get_ls_params(stop=stop, **kwargs)  # type: ignore[misc]
        params["ls_provider"] = PROVIDER
        return params

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        other: ChatOpenAI | None = getattr(self, "responses", None)
        if other is None:
            return super()._generate(messages, *args, **kwargs)  # type: ignore[misc]
        key = _place(other)
        if key in _over_responses:
            return other._generate(messages, *args, **kwargs)
        try:
            return super()._generate(messages, *args, **kwargs)  # type: ignore[misc]
        except openai.APIStatusError as exc:
            if not any(said in str(exc) for said in NEEDS_RESPONSES):
                raise
            log.info("%s asks to be called over the Responses API: %s", key[1], exc)
        try:
            result = other._generate(messages, *args, **kwargs)
        except openai.APIStatusError as exc:
            if exc.status_code not in (401, 403, 404, 405):
                raise
            raise ResponsesNotServed(
                f"{key[1]} can use tools only over OpenAI's Responses API, and the LLM proxy "
                f"doesn't let LUMINA in at {key[0].rstrip('/')}/responses. Ask the people who run "
                f"the proxy to open that address, or take another model. It said: {exc}"
            ) from exc
        _over_responses.add(key)
        return result


class ProxyChatOpenAI(_LuminaProvider, ChatOpenAI):
    # The same model over the Responses API.
    responses: ChatOpenAI | None = Field(default=None, exclude=True, repr=False)


class ProxyAzureChatOpenAI(_LuminaProvider, AzureChatOpenAI):
    responses: ChatOpenAI | None = Field(default=None, exclude=True, repr=False)


class ProxyNotConfigured(RuntimeError):
    pass


def http_client(
    cfg: ProxyConfig,
    transport: httpx.BaseTransport | None = None,
    api_key: str | None = None,
    model_name: str = "",
) -> httpx.Client:
    """With ``api_key``, calls carry it as Azure wants it and not as ``Authorization``. With
    ``model_name``, the answers "too many requests" are counted: the client asks again by itself,
    so nobody else sees them."""

    def as_azure(request: httpx.Request) -> None:
        request.headers.pop("Authorization", None)
        request.headers["api-key"] = api_key or ""

    def count_limited(response: httpx.Response) -> None:
        if model_name and response.status_code == 429:
            meter.add(LIMITED + model_name, 0, failed=True)

    verify: Any = cfg.ca_bundle or cfg.verify_tls
    return httpx.Client(
        verify=verify,
        timeout=cfg.timeout_seconds,
        transport=transport,
        event_hooks={
            "request": [as_azure] if api_key else [],
            "response": [_cost_hook(cfg), count_limited],
        },
    )


# Tests replace this to talk to a fake proxy.
transport: httpx.BaseTransport | None = None


def proxy_model(
    model: LlmModel, cfg: ProxyConfig, key: str | None, retries: int = 2
) -> BaseChatModel:
    if not cfg.base_url:
        raise ProxyNotConfigured(
            "The LLM proxy is not set up yet. The LUMINA Admin sets it under Models, LLM proxy."
        )
    if not key:
        raise ProxyNotConfigured("The LLM proxy has no key yet. The LUMINA Admin sets it.")
    azure = cfg.api_style == "azure"
    common: dict[str, Any] = {
        # Nothing is sent when none is set, so that the model's own default applies.
        "reasoning_effort": model.effort or None,
        "api_key": key,
        "timeout": cfg.timeout_seconds,
        "max_retries": retries,
        "default_headers": dict(cfg.extra_headers) or None,
    }
    # Azure serves the Responses API at one address for all deployments, without an API version.
    # Nothing of an investigation stays with the provider ("store"), as with Chat Completions; so
    # the model's reasoning comes along with the answer, encrypted, and goes back with the next
    # call.
    responses = ChatOpenAI(
        base_url=f"{cfg.base_url}/openai/v1" if azure else cfg.base_url,
        model=model.deployment,
        use_responses_api=True,
        store=False,
        include=["reasoning.encrypted_content"],
        http_client=http_client(cfg, transport, key if azure else None, model.name),
        **common,
    )
    common |= {
        "http_client": http_client(cfg, transport, model_name=model.name),
        "responses": responses,
    }
    if azure:
        chat: BaseChatModel = ProxyAzureChatOpenAI(
            azure_endpoint=cfg.base_url,
            azure_deployment=model.deployment,
            api_version=cfg.api_version,
            model=model.deployment,
            use_responses_api=False,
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


def _place(responses: ChatOpenAI) -> tuple[str, str, str]:
    """What it takes to say that a model is called over the Responses API. With another effort
    level the same deployment may take tools over Chat Completions."""
    base = str(responses.openai_api_base)
    return base, responses.model_name, responses.reasoning_effort or ""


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


# Goes along with the test request, because some models answer only as long as there is no tool.
TEST_TOOL = {
    "type": "function",
    "function": {
        "name": "lumina_test",
        "description": "Only there to see that tools can be sent. Don't call it.",
        "parameters": {"type": "object", "properties": {}},
    },
}


def problem_of(exc: Exception) -> str:
    """In one word why a call got no answer: the HTTP status, or what kind of error it was."""
    return str(getattr(exc, "status_code", None) or type(exc).__name__)


def test_model(model: LlmModel, cfg: ProxyConfig, key: str | None) -> dict[str, Any]:
    """Send one tiny request through the proxy: is it reachable, does it take tools, and what
    does it report? ``problem``: the HTTP status or the kind of error, if the call failed."""
    if model.provider == ModelProvider.demo:
        return {"ok": True, "message": "Demo model: scripted steps, no LLM involved."}
    try:
        chat = proxy_model(model, cfg, key)
        _reset_cost()
        reply = chat.bind_tools([TEST_TOOL]).invoke("Reply with the single word OK.")
    except ProxyNotConfigured as exc:
        return {"ok": False, "message": str(exc)}
    except Exception as exc:  # the proxy's own error text is the useful part
        problem = problem_of(exc)
        message = f"The proxy call failed: {exc}"[:600]
        return {"ok": False, "message": message, "problem": problem}
    usage = getattr(reply, "usage_metadata", None) or {}
    cost = take_cost()
    effort = f" with {model.effort} effort" if model.effort else ""
    parts = [f"{model.name} answered{effort}: {str(reply.text)[:60]!r}."]
    if _place(chat.responses) in _over_responses:
        parts.append("It is called over the Responses API.")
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
