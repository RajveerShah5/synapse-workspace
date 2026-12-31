import secrets

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from synapse.api import create_app
from synapse.auth import COOKIE, provision, session_database
from synapse.db import Viewer, database

HEADERS = {"X-Synapse-Action": "review"}


@pytest.fixture
def session(cluster):
    with TestClient(create_app(), headers=HEADERS) as api:
        yield api


def issue(user="maya", org="northstar"):
    key = secrets.token_hex(32)
    with database(admin=True).begin() as conn:
        provision(conn, Viewer(org, user), key, rotate=True)
    return key


def login(api, key):
    response = api.post("/api/session/login", json={"key": key})
    assert response.status_code == 200
    cookie = response.headers["set-cookie"].lower()
    assert (
        "httponly" in cookie and "samesite=strict" in cookie and "path=/api" in cookie
    )
    me = api.get("/api/me").json()
    api.headers["X-Synapse-Session"] = me["session"]
    return me


def test_auth_required(session):
    for path in (
        "me",
        "evidence",
        "sources",
        "evidence/acme-report",
        "workflows",
        "overview",
        "operations",
        "catalog?q=test",
        "briefs",
    ):
        assert (
            session.get("/api/" + path, headers={"x-user": "maya"}).status_code == 401
        )
    for path in (
        "search",
        "investigate",
        "workflows",
        "workflows/00000000-0000-0000-0000-000000000001",
    ):
        assert session.post("/api/" + path, json={}).status_code == 401
    assert (
        session.post(
            "/api/session/login", json={"key": secrets.token_hex(32)}
        ).status_code
        == 401
    )


def test_sessions_and_tenant_switch(session):
    key = issue()
    assert (
        session.post(
            "/api/session/login",
            json={"key": key},
            headers={"Origin": "https://external.invalid"},
        ).status_code
        == 403
    )
    first = login(session, key)
    assert first["organization"] == "Northstar"
    assert len(session.get("/api/evidence").json()) == 9
    old = session.cookies.get(COOKIE)
    second = login(session, issue(org="meridian"))
    assert second["organization"] == "Meridian"
    assert second["session"] != first["session"]
    assert (
        session.get(
            "/api/evidence", headers={"X-Synapse-Session": first["session"]}
        ).status_code
        == 401
    )
    rows = session.get("/api/evidence?org=northstar", headers={"X-User": "sarah"})
    assert len(rows.json()) == 1 and "CYPRESS" in rows.text and "Acme" not in rows.text
    assert (
        session.get("/api/me", headers={"Cookie": f"{COOKIE}={old}"}).status_code == 401
    )


def test_revoke_expire_and_logout(session):
    key = issue("noah")
    login(session, key)
    assert session.get("/api/evidence/platform-1842").status_code == 404
    assert (
        session.post(
            "/api/session/logout", headers={"origin": "https://external.invalid"}
        ).status_code
        == 403
    )
    old = session.cookies.get(COOKIE)
    assert session.post("/api/session/logout").status_code == 200
    assert (
        session.get("/api/me", headers={"Cookie": f"{COOKIE}={old}"}).status_code == 401
    )
    login(session, key)
    with database(admin=True).begin() as conn:
        conn.execute(text("UPDATE browser_sessions SET expires_at=now()"))
    assert session.get("/api/me").status_code == 401
    login(session, key)
    replacement = issue("noah")
    assert session.get("/api/me").status_code == 401
    assert session.post("/api/session/login", json={"key": key}).status_code == 401
    login(session, replacement)


def test_separate_roles(cluster):
    for engine, sql in [
        (database(), "SELECT * FROM access_keys"),
        (session_database(), "SELECT * FROM resources"),
        (session_database(), "DELETE FROM access_keys"),
    ]:
        with pytest.raises(ProgrammingError), engine.begin() as conn:
            conn.execute(text(sql))


def test_loopback_login_budget(session, monkeypatch):
    monkeypatch.setattr("synapse.auth.monotonic", lambda: 100)
    for _ in range(30):
        assert (
            session.post("/api/session/login", json={"key": "invalid"}).status_code
            == 401
        )
    assert (
        session.post("/api/session/login", json={"key": "invalid"}).status_code == 429
    )
    monkeypatch.setattr("synapse.auth.monotonic", lambda: 161)
    login(session, issue())


def test_persistent_source_scope_and_isolation(session):
    key = issue()
    login(session, key)
    path = "/api/sources/github"
    for _ in range(2):
        assert session.post(path, json={"included": False}).status_code == 200
    login(session, key)
    health = session.get("/api/sources").json()
    assert [s["provider"] for s in health if not s["included"]] == ["github"]
    assert session.get("/api/evidence/platform-1842").status_code == 404
    assert len(session.get("/api/evidence").json()) == 6
    result = session.post(
        "/api/investigate", json={"question": "Who owns #1842?"}
    ).json()
    assert not result["sources"] and not result["can_draft"]
    assert "platform-1842" not in session.get("/api/briefs").text
    assert (
        "platform-1842"
        not in session.post("/api/search", json={"question": "Acme Salesforce"}).text
    )
    login(session, issue("sarah"))
    assert session.get("/api/evidence/platform-1842").status_code == 200
    login(session, issue(org="meridian"))
    assert session.post(path, json={"included": True}).status_code == 404
    login(session, key)
    assert (
        session.post(path, json={"included": True, "user": "noah"}).status_code == 422
    )
    assert session.post(path, json={"included": True}).status_code == 200
    assert session.get("/api/evidence/platform-1842").status_code == 200


def test_rotation_during_model_request(session, monkeypatch):
    from synapse.models import Ollama

    def rotate(*_):
        issue()
        return [0], {"name": "test", "input_tokens": 1, "output_tokens": 1}

    login(session, issue())
    monkeypatch.setattr(Ollama, "choose", rotate)
    answer = session.post(
        "/api/investigate",
        json={"question": "Why did Acme fail again?", "local_model": True},
    )
    assert answer.status_code == 401
    assert "Acme" not in answer.text


def test_rotation_while_planning_prevents_evidence_lookup(session, monkeypatch):
    from synapse.models import Ollama

    def rotate(*_):
        issue()
        return {"dependencies": True, "decisions": False}, {}

    def unexpected(*_):
        pytest.fail("revoked member reached evidence retrieval")

    login(session, issue())
    monkeypatch.setattr(Ollama, "plan", rotate)
    monkeypatch.setattr("synapse.routes.execute", unexpected)
    answer = session.post(
        "/api/investigate",
        json={"question": "Is the launch ready?", "plan_with_model": True},
    )
    assert answer.status_code == 401
