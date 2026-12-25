"""A made-up company sign-in service (OpenID Connect), for the tests. It checks LUMINA's side
as strictly as a real one, and can be told to answer wrongly. With fixtures for browsers that sign
in with it (conftest.py makes them known to every test)."""

import base64
import hashlib
import json
import time
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from lumina import oidc
from lumina.main import create_app

ISSUER = "https://sign-in.example.com/company"
CLIENT_ID = "lumina-web"
SECRET = "s3cret/with+odd:characters"
LUMINA = "https://lumina.test"
ASHA = {"sub": "u-1", "name": "Asha Rao", "preferred_username": "arao", "email": "asha@example.com"}
ADMIN = {"sub": "u-0", "name": "Meera Iyer", "email": "meera@example.com"}
RAVI = {"sub": "u-2", "name": "Ravi K", "preferred_username": "rk", "email": "ravi@example.com"}


def make_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


class SignInService:
    def __init__(self) -> None:
        self.keys = {"k1": make_key()}
        self.kid = "k1"
        self.auth_methods: list[str] | None = ["client_secret_post", "client_secret_basic"]
        self.discovery: dict[str, Any] = {}  # overrides
        self.claims: dict[str, Any] = {}  # overrides in the ID token; None leaves one out
        self.userinfo: dict[str, Any] | None = None
        self.make_token = self._token  # replace it to send something else
        self.down = False
        self.certificate = None  # its public key, when LUMINA proves itself with one
        self.codes: dict[str, dict[str, Any]] = {}
        self.asked: list[str] = []
        self.transport = httpx.MockTransport(self._answer)

    # What the browser does on the company's page

    def sign_in(self, url: str, person: dict[str, Any]) -> str:
        """Sign in on the page LUMINA sent the browser to. Returns the address it goes back to."""
        parts = urlsplit(url)
        assert f"{parts.scheme}://{parts.netloc}{parts.path}" == f"{ISSUER}/authorize"
        q = {k: v[0] for k, v in parse_qs(parts.query).items()}
        assert q["response_type"] == "code" and q["client_id"] == CLIENT_ID
        assert q["redirect_uri"] == f"{LUMINA}/api/v1/auth/callback"
        assert q["code_challenge_method"] == "S256" and "openid" in q["scope"].split()
        code = f"code-{len(self.codes)}"
        self.codes[code] = {**q, "person": person}
        return f"/api/v1/auth/callback?code={code}&state={q['state']}"

    # What the service answers to LUMINA

    def _answer(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("no route to host", request=request)
        path = str(request.url).removeprefix(ISSUER)
        self.asked.append(path)
        if path == "/.well-known/openid-configuration":
            doc = {
                "issuer": ISSUER,
                "authorization_endpoint": f"{ISSUER}/authorize",
                "token_endpoint": f"{ISSUER}/token",
                "jwks_uri": f"{ISSUER}/keys",
                "userinfo_endpoint": f"{ISSUER}/me",
                "end_session_endpoint": f"{ISSUER}/logout",
            }
            if self.auth_methods is not None:
                doc["token_endpoint_auth_methods_supported"] = self.auth_methods
            return httpx.Response(200, json={**doc, **self.discovery})
        if path == "/keys":
            return httpx.Response(200, json={"keys": [self.public(k) for k in self.keys]})
        if path == "/token":
            return self._redeem(request)
        if path == "/me":
            assert request.headers["Authorization"] == "Bearer an-access-token"
            return httpx.Response(200, json=self.userinfo or {})
        return httpx.Response(404)

    def public(self, kid: str) -> dict[str, Any]:
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.keys[kid].public_key()))
        return {**jwk, "kid": kid, "use": "sig"}

    def _redeem(self, request: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        if not self._is_lumina(request, form):
            return httpx.Response(
                401, json={"error": "invalid_client", "error_description": "Wrong secret."}
            )
        asked = self.codes.pop(form["code"], None)  # each code works once
        digest = hashlib.sha256(form["code_verifier"].encode()).digest()
        fits = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
        if (
            asked is None
            or fits != asked["code_challenge"]
            or form["redirect_uri"] != asked["redirect_uri"]
        ):
            return httpx.Response(400, json={"error": "invalid_grant"})
        token = self.make_token(asked["person"], asked["nonce"])
        return httpx.Response(200, json={"id_token": token, "access_token": "an-access-token"})

    def _is_lumina(self, request: httpx.Request, form: dict[str, str]) -> bool:
        if self.certificate is not None:
            said = jwt.decode(
                form["client_assertion"], self.certificate, algorithms=["PS256"], audience=ISSUER
            )
            return said["iss"] == said["sub"] == CLIENT_ID and "client_secret" not in form
        if "client_secret_post" in (self.auth_methods or []):
            return form.get("client_secret") == SECRET and form["client_id"] == CLIENT_ID
        kind, _, pair = request.headers.get("Authorization", "").partition(" ")
        client_id, _, secret = base64.b64decode(pair).decode().partition(":")
        return kind == "Basic" and (unquote(client_id), unquote(secret)) == (CLIENT_ID, SECRET)

    def id_token(self, person: dict[str, Any], nonce: str) -> dict[str, Any]:
        now = int(time.time())
        claims = {
            "iss": ISSUER,
            "aud": CLIENT_ID,
            "iat": now,
            "exp": now + 300,
            "nonce": nonce,
            **person,
            **self.claims,
        }
        return {k: v for k, v in claims.items() if v is not None}

    def _token(self, person: dict[str, Any], nonce: str) -> str:
        claims = self.id_token(person, nonce)
        return jwt.encode(claims, self.keys[self.kid], "RS256", headers={"kid": self.kid})


# --- Browsers that sign in with it ----------------------------------------------------------------

AUTH = "/api/v1/auth"
SETTINGS = "/api/v1/admin/company-sign-in"
WEB = {"X-Lumina-Web": "1"}
VALUES = {"address": LUMINA, "issuer": ISSUER, "client_id": CLIENT_ID, "credential": SECRET}


@pytest.fixture
def company(monkeypatch) -> SignInService:
    service = SignInService()
    monkeypatch.setattr(oidc, "transport", service.transport)
    oidc.forget()
    return service


@pytest.fixture
def browser(settings):
    """A new browser each time: no cookies, HTTPS, and it shows where it is sent."""
    app = create_app(settings)
    with TestClient(app):  # starts and stops LUMINA once

        def make() -> TestClient:
            return TestClient(app, base_url=LUMINA, follow_redirects=False)

        yield make


@pytest.fixture
def admin(browser, admin_password) -> TestClient:
    b = browser()
    body = {"login_id": "admin", "password": admin_password}
    r = b.post("/api/v1/auth/login", json=body, headers={"X-Lumina-User": "Ana"})
    b.headers.update({"Authorization": f"Bearer {r.json()['token']}", "X-Lumina-User": "Ana"})
    return b


def try_it(admin: TestClient, company: SignInService, person=ASHA) -> dict:
    url = admin.post(f"{SETTINGS}/try", headers={"Origin": LUMINA}).json()["url"]
    back = admin.get(company.sign_in(url, person))
    assert back.headers["location"] == "/admin/sign-in"
    return admin.get(SETTINGS).json()["test"]


def switch_on(admin: TestClient, company: SignInService, **values) -> None:
    assert admin.put(SETTINGS, json={**VALUES, **values}).status_code == 200
    assert admin.post(f"{SETTINGS}/mode", json={"mode": "test"}).status_code == 200
    tested = try_it(admin, company, ADMIN)
    assert tested["ok"]
    make_admin(admin, tested["person_id"])
    assert admin.post(f"{SETTINGS}/mode", json={"mode": "on"}).status_code == 200


def make_admin(admin: TestClient, person_id: str) -> None:
    r = admin.put(f"/api/v1/admin/people/{person_id}/role", json={"role": "lumina_admin"})
    assert r.status_code == 200, r.text


def go_in(b: TestClient, company: SignInService, person=ASHA, to="/"):
    """Sign in and return LUMINA's answer to the browser that comes back."""
    away = b.get(f"{AUTH}/sign-in", params={"to": to})
    assert away.status_code == 302 and away.headers["cache-control"] == "no-store"
    return b.get(company.sign_in(away.headers["location"], person))
