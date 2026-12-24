"""OpenID Connect, as much of it as LUMINA needs to sign people in with their company account.

LUMINA is a web application with a server (a "confidential client"): authorization code flow
with PKCE, ID token checked here, no token kept afterwards. The sign-in service's addresses and
keys come from its discovery document, so the LUMINA Admin enters only the issuer.

This module knows the protocol and nothing about LUMINA's people, settings or cookies; that is
``services/sign_in.py``. References: OpenID Connect Core 1.0 and Discovery 1.0, RFC 7636 (PKCE),
RFC 9207 (``iss`` in the answer), RFC 10070 (client authentication with a certificate).
"""

import base64
import hashlib
import hmac
import time
import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

import httpx
import jwt
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa

# Signatures with a public key only. With HS256 anyone who knows the client secret could make
# an ID token, and "none" has no signature at all.
ALGORITHMS = frozenset(
    ("RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA")
)
CLOCK_SKEW = 60  # seconds the two servers' clocks may differ
CACHE_SECONDS = 3600
TIMEOUT = httpx.Timeout(15, connect=10)
DISCOVERY = "/.well-known/openid-configuration"
MICROSOFT = (
    "login.microsoftonline.com",
    "login.microsoftonline.us",
    "login.partner.microsoftonline.cn",
)

# Tests replace this to talk to a made-up sign-in service.
transport: httpx.BaseTransport | None = None


class OidcError(Exception):
    """A sign-in that didn't work. ``reason`` picks the sentence people read; the message has
    the details, for the log and for the LUMINA Admin who tries the sign-in."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason, self.message = reason, message


@dataclass(frozen=True)
class Client:
    """LUMINA as the sign-in service knows it. ``credential`` is a client secret, or a private
    key with its certificate as PEM text."""

    issuer: str
    client_id: str
    credential: str
    redirect_uri: str
    scopes: str = "openid profile email"
    name_field: str = "name"
    ca_bundle: str = ""


@dataclass(frozen=True)
class Provider:
    """What the sign-in service says about itself."""

    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str
    userinfo_endpoint: str
    end_session_endpoint: str
    token_auth_methods: tuple[str, ...]


@dataclass(frozen=True)
class Account:
    """Who signed in. ``issuer`` and ``subject`` together identify the person; the name and the
    e-mail address can change and are only shown."""

    issuer: str
    subject: str
    name: str
    name_from: str  # the field the name was in
    email: str
    fields: tuple[str, ...]  # names of everything the sign-in service sent, for the test page


def is_secure(url: str) -> bool:
    """HTTPS, or a service on this very machine (development)."""
    parts = urlsplit(url)
    if parts.scheme == "https":
        return bool(parts.hostname)
    return parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1", "::1")


# --- Talking to the sign-in service ----------------------------------------------------------


def _http(ca_bundle: str) -> httpx.Client:
    try:
        # Never without checking the certificate: whoever sits in between could be anyone.
        return httpx.Client(
            verify=ca_bundle or True,
            timeout=TIMEOUT,
            transport=transport,
            headers={"User-Agent": "LUMINA", "Accept": "application/json"},
        )
    except OSError as exc:
        raise OidcError("unreachable", f"The CA bundle {ca_bundle} can't be read: {exc}") from exc


def _json(client: httpx.Client, method: str, url: str, what: str, **kwargs: Any) -> dict[str, Any]:
    host = urlsplit(url).netloc
    try:
        r = client.request(method, url, **kwargs)
    except httpx.HTTPError as exc:
        hint = (
            " Its certificate comes from a CA this server doesn't know: enter the company's CA "
            "bundle."
            if "CERTIFICATE_VERIFY_FAILED" in str(exc)
            else ""
        )
        raise OidcError(
            "unreachable", f"{host} can't be reached for {what}: {exc or type(exc).__name__}.{hint}"
        ) from exc
    try:
        body = r.json()
    except ValueError:
        body = None
    if r.status_code != 200 or not isinstance(body, dict):
        said = ""
        if isinstance(body, dict) and body.get("error"):
            said = f": {body['error']} {body.get('error_description') or ''}".rstrip()
        reason = "unreachable" if r.status_code >= 500 else "failed"
        raise OidcError(
            reason, f"{host} answered {r.status_code} to the request for {what}{said[:500]}"
        )
    return body


# (issuer, CA bundle) -> when it was read, and what it said
_providers: dict[tuple[str, str], tuple[float, Provider]] = {}
_keys: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}


def forget() -> None:
    """Read everything again (the settings changed, tests)."""
    _providers.clear()
    _keys.clear()


def discover(issuer: str, ca_bundle: str = "") -> Provider:
    cached = _providers.get((issuer, ca_bundle))
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        return cached[1]
    with _http(ca_bundle) as http:
        doc = _json(http, "GET", issuer.rstrip("/") + DISCOVERY, "its settings")
    said = str(doc.get("issuer") or "")
    if said.rstrip("/") != issuer.rstrip("/"):
        raise OidcError(
            "failed",
            f"The service at {issuer} calls itself {said or 'nothing'}. Enter that as the "
            "issuer, if it is the right one.",
        )
    for name in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        if not is_secure(str(doc.get(name) or "")):
            raise OidcError("failed", f"The sign-in service names no https address as {name}.")
    provider = Provider(
        issuer=said,
        authorization_endpoint=doc["authorization_endpoint"],
        token_endpoint=doc["token_endpoint"],
        jwks_uri=doc["jwks_uri"],
        userinfo_endpoint=_optional_url(doc, "userinfo_endpoint"),
        end_session_endpoint=_optional_url(doc, "end_session_endpoint"),
        # Left out means client_secret_basic (Discovery 1.0, section 3).
        token_auth_methods=tuple(
            doc.get("token_endpoint_auth_methods_supported") or ("client_secret_basic",)
        ),
    )
    _providers[(issuer, ca_bundle)] = (time.monotonic(), provider)
    return provider


def _optional_url(doc: dict[str, Any], name: str) -> str:
    url = str(doc.get(name) or "")
    return url if is_secure(url) else ""


def _signing_key(http: httpx.Client, provider: Provider, ca_bundle: str, header: dict[str, Any]):
    """The public key that the ID token names. A key we don't know yet means that the service
    changed its keys, so they are read again once."""
    slot = (provider.jwks_uri, ca_bundle)
    cached = _keys.get(slot)
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        key = _pick(cached[1], header)
        if key is not None:
            return key
    jwks = _json(http, "GET", provider.jwks_uri, "its keys")
    _keys[slot] = (time.monotonic(), jwks)
    key = _pick(jwks, header)
    if key is None:
        raise OidcError("failed", "The ID token is signed with a key the service doesn't list.")
    return key


def _pick(jwks: dict[str, Any], header: dict[str, Any]) -> jwt.PyJWK | None:
    alg, kid = header["alg"], header.get("kid")
    kind = {"RS": "RSA", "PS": "RSA", "ES": "EC", "Ed": "OKP"}[alg[:2]]
    fitting = [
        k
        for k in jwks.get("keys") or []
        if isinstance(k, dict)
        and k.get("kty") == kind
        and k.get("use", "sig") == "sig"
        and k.get("alg", alg) == alg
        and (kid is None or k.get("kid") == kid)
    ]
    if len(fitting) != 1:
        return None
    try:
        return jwt.PyJWK(fitting[0], algorithm=alg)
    except jwt.PyJWTError:
        return None


# --- The certificate, when LUMINA has one instead of a secret --------------------------------


@dataclass(frozen=True)
class Certificate:
    key: rsa.RSAPrivateKey
    thumbprint: str
    expires_on: date


def is_certificate(credential: str) -> bool:
    return credential.lstrip().startswith("-----BEGIN")


def read_certificate(pem: str) -> Certificate:
    """A private key and its certificate from one PEM text, in any order. Raises ValueError with
    a sentence for the LUMINA Admin."""
    data = pem.strip().encode()
    try:
        certificate = x509.load_pem_x509_certificate(data)
    except ValueError as exc:
        raise ValueError("The text has no certificate (BEGIN CERTIFICATE).") from exc
    start = pem.find("PRIVATE KEY-----")
    if start < 0:
        raise ValueError("The text has no private key (BEGIN PRIVATE KEY).")
    block = pem[pem.rfind("-----BEGIN", 0, start) :]
    end = block.find("-----END")
    block = block[: block.find("-----", end + 8) + 5]
    try:
        key = serialization.load_pem_private_key(block.encode(), password=None)
    except (ValueError, TypeError) as exc:
        raise ValueError("The private key can't be read. It must have no passphrase.") from exc
    if not isinstance(key, rsa.RSAPrivateKey):
        raise ValueError("The private key must be an RSA key.")
    if certificate.public_key() != key.public_key():
        raise ValueError("The private key doesn't belong to the certificate.")
    return Certificate(
        key=key,
        thumbprint=_b64(certificate.fingerprint(hashes.SHA256())),
        expires_on=certificate.not_valid_after_utc.date(),
    )


def _assertion(client: Client, provider: Provider) -> str:
    """A short-lived signed statement "I am this client". The standard names the issuer as its
    audience (RFC 10070); Microsoft's documentation names the token address."""
    certificate = read_certificate(client.credential)
    now = int(time.time())
    microsoft = urlsplit(provider.token_endpoint).hostname in MICROSOFT
    return jwt.encode(
        {
            "iss": client.client_id,
            "sub": client.client_id,
            "aud": provider.token_endpoint if microsoft else provider.issuer,
            "jti": str(uuid.uuid4()),
            "iat": now,
            "nbf": now,
            "exp": now + 300,
        },
        certificate.key,
        algorithm="PS256",
        headers={"x5t#S256": certificate.thumbprint},
    )


# --- Signing in ------------------------------------------------------------------------------


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def challenge(verifier: str) -> str:
    return _b64(hashlib.sha256(verifier.encode()).digest())


def authorization_url(client: Client, *, state: str, nonce: str, verifier: str) -> str:
    """Where the browser goes to sign in."""
    provider = discover(client.issuer, client.ca_bundle)
    query = urlencode(
        {
            "response_type": "code",
            "client_id": client.client_id,
            "redirect_uri": client.redirect_uri,
            "scope": client.scopes,
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge(verifier),
            "code_challenge_method": "S256",
        },
        quote_via=quote,
    )
    joint = "&" if urlsplit(provider.authorization_endpoint).query else "?"
    return f"{provider.authorization_endpoint}{joint}{query}"


def sign_out_url(client: Client, back_to: str) -> str:
    """Where the browser goes to end the company sign-in too, or "" if the service has no such
    page or can't be reached. Never a reason to fail: LUMINA's own sign-out is done by then."""
    try:
        provider = discover(client.issuer, client.ca_bundle)
    except OidcError:
        return ""
    if not provider.end_session_endpoint:
        return ""
    query = urlencode({"client_id": client.client_id, "post_logout_redirect_uri": back_to})
    joint = "&" if urlsplit(provider.end_session_endpoint).query else "?"
    return f"{provider.end_session_endpoint}{joint}{query}"


def redeem(client: Client, *, code: str, verifier: str, nonce: str, issuer: str = "") -> Account:
    """Exchange the code from the browser for the ID token, check it, and say who it is.
    ``issuer`` is the ``iss`` of the answer, if the service sent one (RFC 9207)."""
    provider = discover(client.issuer, client.ca_bundle)
    if issuer and issuer != provider.issuer:
        raise OidcError("failed", f"The answer came from {issuer}, not from {provider.issuer}.")
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": client.redirect_uri,
        "code_verifier": verifier,
        "client_id": client.client_id,
    }
    headers = {}
    if is_certificate(client.credential):
        form["client_assertion_type"] = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
        form["client_assertion"] = _assertion(client, provider)
    elif "client_secret_post" in provider.token_auth_methods:
        form["client_secret"] = client.credential
    else:
        pair = f"{quote(client.client_id, safe='')}:{quote(client.credential, safe='')}"
        headers["Authorization"] = f"Basic {base64.b64encode(pair.encode()).decode()}"
    with _http(client.ca_bundle) as http:
        tokens = _json(
            http, "POST", provider.token_endpoint, "the ID token", data=form, headers=headers
        )
        claims = _checked(http, client, provider, str(tokens.get("id_token") or ""), nonce)
        name, name_from = _name(claims, client.name_field)
        if name_from not in (client.name_field, "name") and provider.userinfo_endpoint:
            # Some services put only the bare minimum into the ID token and the rest here.
            more = _userinfo(http, provider, str(tokens.get("access_token") or ""), claims["sub"])
            claims = {**more, **claims}
            name, name_from = _name(claims, client.name_field)
    return Account(
        issuer=claims["iss"],
        subject=claims["sub"],
        name=name,
        name_from=name_from,
        email=_text(claims.get("email")),
        fields=tuple(sorted(claims)),
    )


def _checked(
    http: httpx.Client, client: Client, provider: Provider, token: str, nonce: str
) -> dict[str, Any]:
    """The claims of an ID token after every check of OpenID Connect Core 3.1.3.7."""
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise OidcError("failed", "The sign-in service sent no ID token.") from exc
    if header.get("alg") not in ALGORITHMS:
        raise OidcError("failed", f"The ID token is signed with {header.get('alg')!r}.")
    key = _signing_key(http, provider, client.ca_bundle, header)
    try:
        claims = jwt.decode(
            token,
            key=key,
            algorithms=[header["alg"]],
            audience=client.client_id,
            issuer=provider.issuer,
            leeway=CLOCK_SKEW,
            options={"require": ["iss", "sub", "aud", "exp", "iat"]},
        )
    except jwt.PyJWTError as exc:
        raise OidcError("failed", f"The ID token is not valid: {exc}") from exc
    several = isinstance(claims["aud"], list) and len(claims["aud"]) > 1
    if claims.get("azp", None if several else client.client_id) != client.client_id:
        raise OidcError("failed", "The ID token was made for another application.")
    if not hmac.compare_digest(_text(claims.get("nonce")).encode(), nonce.encode()):
        raise OidcError("failed", "The ID token belongs to another sign-in (nonce).")
    if not isinstance(claims["sub"], str) or not 0 < len(claims["sub"]) <= 255:
        raise OidcError("failed", "The ID token doesn't say who signed in (sub).")
    return claims


def _userinfo(
    http: httpx.Client, provider: Provider, access_token: str, subject: str
) -> dict[str, Any]:
    if not access_token:
        return {}
    try:
        info = _json(
            http,
            "GET",
            provider.userinfo_endpoint,
            "the name",
            headers={"Authorization": f"Bearer {access_token}"},
        )
    except OidcError:
        return {}  # the ID token has said who it is; only the name is worse
    return info if info.get("sub") == subject else {}


def _text(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _name(claims: dict[str, Any], field: str) -> tuple[str, str]:
    """The person's name, and the field it was in: the chosen one if it is there, else the full
    name, else its parts, and the login name only when there is nothing better."""
    for candidate in (field, "name"):
        if _text(claims.get(candidate)):
            return _text(claims[candidate]), candidate
    parts = " ".join(filter(None, (_text(claims.get(k)) for k in ("given_name", "family_name"))))
    if parts:
        return parts, "given_name, family_name"
    for candidate in ("preferred_username", "upn", "email"):
        if _text(claims.get(candidate)):
            return _text(claims[candidate]), candidate
    return claims["sub"], "sub"
