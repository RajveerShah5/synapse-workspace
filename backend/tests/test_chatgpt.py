"""Exercise the local plan connection without a real ChatGPT account or API key."""

import base64
import json
from hashlib import sha256
from io import BytesIO
from time import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from synapse import chatgpt
from synapse.api import create_app
from test_gpt import PLAN, QUESTION, response
from test_sessions import HEADERS, issue, login

BASE = "http://127.0.0.1:8010"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
ASK = {"question": QUESTION, "gpt": "plan", "chatgpt_model": "sample"}


@pytest.fixture
def session(cluster, tmp_path, monkeypatch):
    monkeypatch.setenv("SYNAPSE_CHATGPT_DIR", str(tmp_path / "plan"))
    monkeypatch.setenv("SYNAPSE_OPENAI_VIEWER", "northstar:maya")
    monkeypatch.setenv("SYNAPSE_OPENAI_API_KEY", "must-never-use")
    app = create_app()
    server = app.state.chatgpt
    provider = SimpleNamespace(
        claims={}, scope=chatgpt.PERMISSION, requests=[], events=[], revoke=True
    )
    monkeypatch.setattr(
        server.keys,
        "get_signing_key_from_jwt",
        lambda _: SimpleNamespace(key=KEY.public_key()),
    )

    def exchange(path, form=None, bearer=None):
        provider.requests.append((path, form, bearer))
        if path == "/v1/models":
            assert bearer == "test-access"
            return {
                "models": [
                    {
                        "slug": "internal",
                        "visibility": "hidden",
                        "display_name": "Hidden",
                    },
                    {"slug": "sample", "visibility": "list", "display_name": "Sample"},
                ]
            }
        assert form["client_id"] == "issued"
        if path == "revoke":
            assert form["token_type_hint"] == "refresh_token"
            if not provider.revoke:
                raise OSError
            return
        assert (
            path == "token"
            and form["resource"] == chatgpt.RESOURCE
            and "scope" not in form
        )
        if form["grant_type"] == "refresh_token":
            assert form["refresh_token"] == "test-refresh"
            return {
                "access_token": "test-access",
                "refresh_token": "rotated",
                "expires_in": 3600,
            }
        q = provider.auth
        assert (
            form["grant_type"] == "authorization_code" and form["code"] == "test-code"
        )
        assert form["redirect_uri"] == BASE + chatgpt.CALLBACK
        assert (
            base64.urlsafe_b64encode(sha256(form["code_verifier"].encode()).digest())
            .decode()
            .rstrip("=")
            == q["code_challenge"]
        )
        claims = {
            "iss": chatgpt.ISSUER,
            "aud": "issued",
            "nonce": q["nonce"],
            "sub": "account",
            "exp": int(time()) + 600,
            **provider.claims,
        }
        return {
            "id_token": jwt.encode(claims, KEY, algorithm="RS256"),
            "scope": provider.scope,
            "access_token": "test-access",
            "refresh_token": "test-refresh",
            "expires_in": 3600,
        }

    monkeypatch.setattr(chatgpt, "exchange", exchange)

    class Connection:
        def __init__(self, host, timeout):
            assert host == "api.openai.com"

        def request(self, method, path, body, headers):
            assert method == "POST" and path == "/v1/responses"
            assert headers["Authorization"] == "Bearer test-access"
            data = json.loads(body)
            assert (
                data["model"] == "sample"
                and data["stream"] is True
                and data["store"] is False
            )
            provider.requests.append(
                (path, json.loads(data["input"][0]["content"][0]["text"]), None)
            )

        def getresponse(self):
            raw = (
                b"event: response.created\n\ndata: "
                + json.dumps(provider.events.pop(0)).encode()
                + b"\n\n"
            )
            stream = BytesIO(raw)
            stream.status = 200
            return stream

        def close(self):
            pass

    monkeypatch.setattr("synapse.models.HTTPSConnection", Connection)
    with TestClient(app, base_url=BASE, headers=HEADERS) as api:
        key = issue()
        login(api, key)
        api.provider = provider
        api.key = key
        yield api


def start(api):
    r = api.post("/api/chatgpt/start", json={})
    assert r.status_code == 200
    url = urlparse(r.json()["url"])
    assert url.hostname == "auth.openai.com" and url.scheme == "https"
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert q["code_challenge_method"] == "S256" and q["ext_agent_host_id"].startswith(
        "urn:uuid:"
    )
    assert chatgpt.PERMISSION in q["scope"].split()
    api.provider.auth = q
    return q


def finish(api, **params):
    result = api.get(
        chatgpt.CALLBACK,
        params={
            "state": api.provider.auth["state"],
            "code": "test-code",
            "client_id": "issued",
            **params,
        },
        follow_redirects=False,
    )
    assert result.status_code == 303
    return result.headers["location"].split("=")[1].split("#")[0]


def models(api):
    assert api.post("/api/chatgpt/models", json={}).json() == {"sample": "Sample"}


def test_plan_connection(session, tmp_path):
    api = session
    q = start(api)
    assert q["client_id"] == chatgpt.DYNAMIC and q["agent_name_hint"] == "Synapse"
    assert finish(api) == "welcome" and finish(api) == "invalid"
    models(api)
    public = api.get("/api/chatgpt")
    assert public.json()["connected"] and "test-access" not in public.text
    for file in (tmp_path / "plan").iterdir():
        assert file.stat().st_mode & 0o077 == 0
        assert (
            "test-access" not in file.read_text()
            and "test-refresh" not in file.read_text()
        )
    assert (
        api.post(
            "/api/investigate", json={**ASK, "chatgpt_model": "internal"}
        ).status_code
        == 422
    )
    grant = next(iter(api.app.state.chatgpt.sessions.values()))
    grant.expires = 0
    api.provider.events = [{"type": "response.completed", "response": response(PLAN)}]
    trace = api.post("/api/investigate", json=ASK).json()["trace"]
    assert (
        trace["chatgpt_plan"]
        and trace["openai_attempts"] == 1
        and trace["planning"]["mode"] == "openai"
    )
    assert api.provider.requests[-1][1] == {"question": QUESTION}
    assert api.post("/api/chatgpt/disconnect", json={}).json()["revoked"]
    assert api.provider.requests[-1][1]["token"] == "rotated"
    assert api.post("/api/investigate", json=ASK).status_code == 403
    again = start(api)
    assert again["client_id"] == "issued" and "agent_name_hint" not in again
    assert (
        again["ext_agent_host_id"] == q["ext_agent_host_id"]
        and again["nonce"] != q["nonce"]
    )
    assert finish(api, client_id="other") == "invalid"
    start(api)
    api.provider.claims = {"sub": "different"}
    assert finish(api) == "invalid"
    start(api)
    api.provider.claims = {}
    assert finish(api) == "connected"
    api.post("/api/session/logout", json={})
    assert (
        api.provider.requests[-1][0] == "revoke" and not api.app.state.chatgpt.sessions
    )


@pytest.mark.parametrize(
    "claims,scope",
    [
        ({"nonce": "wrong"}, chatgpt.PERMISSION),
        ({"aud": "wrong"}, chatgpt.PERMISSION),
        ({"iss": "unknown"}, chatgpt.PERMISSION),
        ({"exp": 1}, chatgpt.PERMISSION),
        ({}, "openid profile"),
    ],
)
def test_grant_requires_identity_and_scope(session, claims, scope):
    start(session)
    session.provider.claims = claims
    session.provider.scope = scope
    assert finish(session, scope=chatgpt.PERMISSION) in (
        "error",
        "invalid",
        "permission",
    )
    assert session.post("/api/investigate", json=ASK).status_code == 403


def test_cancel_and_binding(session):
    api = session
    start(api)
    assert finish(api, error="access_denied") == "denied"
    start(api)
    assert finish(api, state="bad") == "invalid"
    start(api)
    assert finish(api, client_id="") == "invalid"
    assert not api.provider.requests
    start(api)
    assert finish(api) == "welcome"
    models(api)
    with TestClient(api.app, base_url=BASE, headers=HEADERS) as other:
        login(other, api.key)
        assert not other.get("/api/chatgpt").json()["connected"]
        assert other.post("/api/investigate", json=ASK).status_code == 403
    api.provider.revoke = False
    assert not api.post("/api/chatgpt/disconnect", json={}).json()["revoked"]
    assert api.post("/api/investigate", json=ASK).status_code == 403


def test_no_retry_or_paid_fallback(session):
    start(session)
    assert finish(session) == "welcome"
    models(session)
    for event in [
        {"type": "response.created"},
        {"type": "response.incomplete"},
        {
            "type": "response.failed",
            "response": {
                "error": {"code": "subscription_sharing_usage_limit_exceeded"}
            },
        },
    ]:
        session.provider.events = [event]
        trace = session.post(
            "/api/investigate", json={**ASK, "gpt": "plan_and_select"}
        ).json()["trace"]
        assert trace["planning"]["mode"] == "fallback" and trace["openai_attempts"] == 1
    assert trace["chatgpt_error"] == "limit"
