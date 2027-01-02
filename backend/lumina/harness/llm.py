"""Chat models: those behind an LLM endpoint, and the demo model.

Each model is called at the endpoint it belongs to (M-1, F-26, F-64; :mod:`.endpoints` finds it):
Azure OpenAI style, OpenAI style or Anthropic's Messages API, with tool calling. Tokens come from
each response's usage. A company's proxy may also return the cost of each call; where it puts it (a
field of the body or a header) is a setting of the endpoint, so the HTTP client reads every response
once and keeps the cost for the harness (:func:`take_cost`).

GPT models are called over the Chat Completions API. OpenAI's newer ones take tools only over the
Responses API, so a model that says so is called there from then on (:class:`_LuminaProvider`).

Every LUMINA model reports the provider ``lumina``, so Deep Agents applies LUMINA's own
harness profile (no shell tool, no general-purpose sub-agent yet) to all of them.
"""

import json
import logging
import threading
from collections.abc import Mapping
from dataclasses import replace
from decimal import Decimal, InvalidOperation
from typing import Any

import anthropic
import httpx
import openai
from langchain_anthropic import ChatAnthropic
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatResult
from langchain_openai import AzureChatOpenAI, ChatOpenAI
from pydantic import Field

from lumina.harness.config import SET_UP, EndpointConfig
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

# Gemini (3 and later) seals what it thought in a signature on its tool calls, and refuses them when
# it doesn't come back. LangChain drops it, so LUMINA keeps it with the message, under this name.
SIGNED = "lumina_signed"
# What Google says to send for a tool call of another model, which has none:
# https://ai.google.dev/gemini-api/docs/generate-content/thought-signatures
UNSIGNED = {"google": {"thought_signature": "skip_thought_signature_validator"}}
# Those that refused a tool call for that, until LUMINA restarts.
_want_signatures: set[tuple[str, str, str]] = set()


def _reset_cost() -> None:
    _last.cost = None


def take_cost() -> Decimal | None:
    """The cost the endpoint reported for the last call made in this thread."""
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


def find_cost(body: Any, headers: Mapping[str, str], cfg: EndpointConfig) -> Decimal | None:
    """The cost of a call: from the configured header, else from the configured field
    (looked up in ``usage`` first, then at the top of the response; dots for nesting)."""
    if cfg.cost_header:
        name = cfg.cost_header.lower()
        found = _to_decimal(next((v for k, v in headers.items() if k.lower() == name), None))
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


def _cost_hook(cfg: EndpointConfig):  # noqa: ANN202
    def on_response(response: Any) -> None:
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
    """The model needs the Responses API, and its endpoint doesn't serve it."""


class ModelRefused(RuntimeError):
    """The model didn't want to answer."""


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
            text = str(exc).lower().replace("_", " ")
            if "thought signature" in text:
                # It is missing on the tool call of another model. Otherwise it isn't valid, for
                # example because it came from another account.
                log.info("%s wants a signature on each tool call: %s", key[1], exc)
                _want_signatures.add(key)
                kwargs["lumina_unsigned"] = "missing" not in text
                return super()._generate(messages, *args, **kwargs)  # type: ignore[misc]
            if not any(said in str(exc) for said in NEEDS_RESPONSES):
                raise
            log.info("%s asks to be called over the Responses API: %s", key[1], exc)
        try:
            result = other._generate(messages, *args, **kwargs)
        except openai.APIStatusError as exc:
            if exc.status_code not in (401, 403, 404, 405):
                raise
            raise ResponsesNotServed(
                f"{key[1]} can use tools only over OpenAI's Responses API, and its endpoint "
                f"doesn't let LUMINA in at {key[0].rstrip('/')}/responses. Ask the people who run "
                f"it to open that address, or take another model. It said: {exc}"
            ) from exc
        _over_responses.add(key)
        return result


class _Signatures:
    """Gives Gemini the signatures of its tool calls back (``SIGNED``)."""

    responses: ChatOpenAI | None

    def _create_chat_result(self, response: Any, *args: Any, **kwargs: Any) -> ChatResult:
        result = super()._create_chat_result(response, *args, **kwargs)  # type: ignore[misc]
        body = response if isinstance(response, dict) else response.model_dump(warnings=False)
        for generation, choice in zip(result.generations, body.get("choices") or [], strict=False):
            calls = (choice.get("message") or {}).get("tool_calls") or []
            signed = {c.get("id"): c["extra_content"] for c in calls if c.get("extra_content")}
            if signed and self.responses is not None:
                at = list(_place(self.responses)[:2])
                generation.message.additional_kwargs[SIGNED] = {"at": at, "calls": signed}
        return result

    def _get_request_payload(
        self, input_: Any, *, lumina_unsigned: bool = False, **kwargs: Any
    ) -> dict:
        payload = super()._get_request_payload(input_, **kwargs)  # type: ignore[misc]
        if self.responses is None or "messages" not in payload:
            return payload
        place = _place(self.responses)
        messages = self._convert_input(input_).to_messages()  # type: ignore[attr-defined]
        for message, sent in zip(messages, payload["messages"], strict=True):
            if not (calls := sent.get("tool_calls")):
                continue
            kept = message.additional_kwargs.get(SIGNED) or {}
            # Other models refuse what they don't know, and can't read each other's.
            own = kept.get("calls", {}) if kept.get("at") == list(place[:2]) else {}
            if own and not lumina_unsigned:
                for call in calls:
                    if call["id"] in own:
                        call["extra_content"] = own[call["id"]]
            elif place in _want_signatures:
                calls[0]["extra_content"] = UNSIGNED  # one for all calls of an answer
        return payload


class ProxyChatOpenAI(_Signatures, _LuminaProvider, ChatOpenAI):
    # The same model over the Responses API.
    responses: ChatOpenAI | None = Field(default=None, exclude=True, repr=False)


class ProxyAzureChatOpenAI(_Signatures, _LuminaProvider, AzureChatOpenAI):
    responses: ChatOpenAI | None = Field(default=None, exclude=True, repr=False)


class ProxyChatAnthropic(_LuminaProvider, ChatAnthropic):
    """Claude over Anthropic's Messages API."""

    @property
    def _llm_type(self) -> str:
        # Another name than LangChain's own. Then it marks what may be cached inside the messages:
        # the other way, at the top of the request, works only at Anthropic itself and not at the
        # clouds that a company's proxy may call.
        return "lumina-anthropic"

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> ChatResult:
        if kwargs.get("tools"):
            # The next call repeats all of this one. Claude reads it from the cache only if it was
            # asked to keep it; GPT models do that by themselves.
            kwargs.setdefault("cache_control", {"type": "ephemeral"})
        result = super()._generate(messages, *args, **kwargs)
        message = result.generations[0].message
        if message.response_metadata.get("stop_reason") == "refusal":
            raise ModelRefused(
                "The model refused to answer this. Try again, or pick another model."
            )
        return result


class EndpointNotReady(RuntimeError):
    """A model can't be called, because its endpoint isn't set up. People read the text in their
    investigation, so it names the model: only LUMINA Admins know the endpoints."""


def http_client(
    cfg: EndpointConfig,
    transport: Any = None,
    api_key: str | None = None,
    model_name: str = "",
    kind: Any = httpx.Client,
    key_header: str = "api-key",
) -> Any:
    """With ``api_key``, calls carry it in ``key_header`` and not as ``Authorization``. With
    ``model_name``, the answers "too many requests" are counted: the client asks again by itself,
    so nobody else sees them. ``kind``: Anthropic's client wants one of its own library."""

    def with_key(request: Any) -> None:
        request.headers.pop("Authorization", None)
        request.headers[key_header] = api_key or ""

    def count_limited(response: Any) -> None:
        if model_name and response.status_code == 429:
            meter.add(LIMITED + model_name, 0, failed=True)

    verify: Any = cfg.ca_bundle or cfg.verify_tls
    return kind(
        verify=verify,
        timeout=cfg.timeout_seconds,
        transport=transport,
        event_hooks={
            "request": [with_key] if api_key else [],
            "response": [_cost_hook(cfg), count_limited],
        },
    )


# Tests replace these to talk to a stand-in. Anthropic's client has an HTTP library of its own.
transport: httpx.BaseTransport | None = None
anthropic_transport: Any = None


def endpoint_model(
    model: LlmModel, cfg: EndpointConfig, key: str | None, retries: int = 2
) -> BaseChatModel:
    if not cfg.base_url:
        raise EndpointNotReady(f"The endpoint of {model.name} has no address yet. {SET_UP}")
    if not key:
        raise EndpointNotReady(f"The endpoint of {model.name} has no key yet. {SET_UP}")
    if cfg.api_style == "anthropic":
        return _claude(model, cfg, key, retries)
    azure, address = cfg.api_style == "azure", cfg.address(model.deployment)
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
        base_url=f"{address}/openai/v1" if azure else address,
        model=model.deployment,
        use_responses_api=True,
        store=False,
        include=["reasoning.encrypted_content"],
        http_client=http_client(cfg, transport, key if azure else None, model.name),
        **common,
    )
    versioned = azure and bool(cfg.api_version)  # only then there is a client of its own
    common |= {
        "http_client": http_client(
            cfg, transport, key if azure and not versioned else None, model.name
        ),
        "responses": responses,
    }
    if versioned:
        chat: BaseChatModel = ProxyAzureChatOpenAI(
            azure_endpoint=address,
            azure_deployment=model.deployment,
            api_version=cfg.api_version,
            model=model.deployment,
            use_responses_api=False,
            **common,
        )
    else:
        chat = ProxyChatOpenAI(
            base_url=f"{address}/openai/deployments/{model.deployment}" if azure else address,
            model=model.deployment,
            use_responses_api=False,
            **common,
        )
    chat.profile = {"max_input_tokens": model.context_window}
    return chat


# The longest answer LUMINA asks Claude for, its thinking included. Claude wants to be told, and
# LangChain would say 4,096 for a deployment whose name it doesn't know: too short for a report.
MAX_ANSWER, UNKNOWN_MAX_ANSWER = 64_000, 32_000


def _claude(model: LlmModel, cfg: EndpointConfig, key: str, retries: int) -> ProxyChatAnthropic:
    chat = ProxyChatAnthropic(
        base_url=cfg.address(model.deployment),
        model=model.deployment,
        api_key=key,
        # Nothing is sent when none is set. "none" is a level of GPT models only.
        effort=model.effort if model.effort not in ("", "none") else None,
        max_tokens=UNKNOWN_MAX_ANSWER,
        timeout=cfg.timeout_seconds,
        max_retries=retries,
        default_headers=dict(cfg.extra_headers) or None,
        # The client would send the key as "Authorization". Microsoft's Foundry and older gateways
        # read only the header that the API began with, and Anthropic itself still takes it.
        http_client=http_client(
            cfg,
            anthropic_transport,
            key,
            model.name,
            kind=anthropic.DefaultHttpxClient,
            key_header="x-api-key",
        ),
        anthropic_proxy=None,
    )
    known: dict[str, Any] = dict(chat.profile or {})
    if longest := known.get("max_output_tokens"):
        chat.max_tokens = min(longest, MAX_ANSWER)
    # What LangChain knows about the model stays: whether it takes "adaptive" thinking, for example.
    chat.profile = {**known, "max_input_tokens": model.context_window}  # type: ignore[assignment]
    return chat


def _place(responses: ChatOpenAI) -> tuple[str, str, str]:
    """What it takes to say that a model is called over the Responses API. With another effort
    level the same deployment may take tools over Chat Completions."""
    base = str(responses.openai_api_base)
    return base, responses.model_name, responses.reasoning_effort or ""


def make_model(model: LlmModel, cfg: EndpointConfig, key: str | None) -> BaseChatModel:
    if model.provider == ModelProvider.demo:
        from lumina.harness.demo_model import SLOW_SECONDS, DemoModel  # noqa: PLC0415

        slow = "slow" in model.deployment.lower()
        demo = DemoModel(model_name=model.name, seconds=SLOW_SECONDS if slow else 0)
        demo.profile = {"max_input_tokens": model.context_window}
        return demo
    return endpoint_model(model, cfg, key)


def make_decision_model(
    model: LlmModel, cfg: EndpointConfig, key: str | None, timeout: int
) -> BaseChatModel:
    """The decision model: one try with a short time limit, because the agent waits for it
    and a check that fails only means that the result goes through."""
    if model.provider == ModelProvider.demo:
        from lumina.harness.demo_model import DemoDecisionModel  # noqa: PLC0415

        return DemoDecisionModel(model_name=model.name)
    return endpoint_model(model, replace(cfg, timeout_seconds=timeout), key, retries=0)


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


def test_model(model: LlmModel, cfg: EndpointConfig, key: str | None) -> dict[str, Any]:
    """Send one tiny request to the model's endpoint: is it reachable, does it take tools, and what
    does it report? ``problem``: the HTTP status or the kind of error, if the call failed."""
    if model.provider == ModelProvider.demo:
        return {"ok": True, "message": "Demo model: scripted steps, no LLM involved."}
    try:
        chat = endpoint_model(model, cfg, key)
        _reset_cost()
        reply = chat.bind_tools([TEST_TOOL]).invoke("Reply with the single word OK.")
    except EndpointNotReady as exc:
        return {"ok": False, "message": str(exc)}
    except Exception as exc:  # the endpoint's own error text is the useful part
        problem = problem_of(exc)
        message = f"The call failed: {exc}"[:600]
        return {"ok": False, "message": message, "problem": problem}
    usage = getattr(reply, "usage_metadata", None) or {}
    cost = take_cost()
    effort = f" with {model.effort} effort" if model.effort else ""
    parts = [f"{model.name} answered{effort}: {str(reply.text)[:60]!r}."]
    other = getattr(chat, "responses", None)
    if other is not None and _place(other) in _over_responses:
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
