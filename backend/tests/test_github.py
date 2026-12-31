"""Drive the HTTP adapter against only an ephemeral, synthetic loopback service."""

import json
import threading
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import member_app
from fastapi.testclient import TestClient
from sqlalchemy import text
from synapse.connectors.github import GitHub
from synapse.connectors.oauth import VERIFY, DeviceGrant
from synapse.db import Viewer, authorized, database, ingest_database
from synapse.github_sync import poll
from synapse.intelligence import investigate
from synapse.sync import ImportFailure

REPO = "sample-lab/platform"
META = {"id": 123, "private": True, "has_issues": True, "full_name": REPO}
REVIEWER = Viewer("github-lab", "reviewer")


def issue(number):
    return {
        "repository_url": "https://api.github.com/repos/" + REPO,
        "id": number + 300,
        "number": number,
        "title": "Synthetic sync regression",
        "body": "Retry is unconfirmed",
        "created_at": "2026-03-21T14:00:00Z",
        "updated_at": "2026-03-22T10:00:00Z",
        "state": "open",
        "user": {"login": "sample-author"},
        "assignees": [{"login": "sample-owner"}],
    }


@pytest.fixture
def lab(cluster, monkeypatch):
    state = {
        "meta": META.copy(),
        "pages": [[issue(4), dict(issue(5), pull_request={})], [issue(6)]],
        "requests": [],
        "fail": [],
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            url = urlsplit(self.path)
            assert self.headers["Authorization"] == "Bearer " + state.get(
                "token", "synthetic"
            )
            assert self.headers["X-GitHub-Api-Version"] == "2026-03-10"
            state["requests"].append(self.path)
            if url.path == "/repos/" + REPO:
                self.send_response(200)
                payload = state["meta"]
            else:
                assert url.path == "/repos/" + REPO + "/issues"
                query = parse_qs(url.query)
                assert query["state"] == ["all"]
                page = int(query["page"][0])
                if page == 2 and state["fail"]:
                    self.send_response(state["fail"].pop(0))
                    self.send_header("Location", "https://untrusted.invalid/")
                    self.end_headers()
                    self.wfile.write(b"hidden provider failure detail")
                    return
                self.send_response(200)
                if page < len(state["pages"]):
                    self.send_header("Link", '<https://untrusted.invalid/>; rel="next"')
                payload = state["pages"][page - 1]
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode())

    http = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=http.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    source = GitHub(REPO, 123, "synthetic")
    monkeypatch.setattr(
        GitHub, "_connect", lambda self: HTTPConnection(*http.server_address, timeout=3)
    )
    try:
        yield source, state, ingest_database()
    finally:
        http.shutdown()
        thread.join()
        http.server_close()
        with database(admin=True).begin() as conn:
            for table in (
                "sync_events",
                "access_grants",
                "resource_versions",
                "resources",
                "sync_state",
            ):
                conn.execute(text(f"DELETE FROM {table} WHERE org='github-lab'"))


def visible(viewer=REVIEWER):
    with authorized(database(), viewer) as conn:
        return conn.execute(
            text("""
            SELECT DISTINCT ON (r.id) r.id,r.source_uri,v.revision,v.body,v.occurred_at,v.source_updated_at
            FROM resources r JOIN resource_versions v ON (v.org,v.resource_id)=(r.org,r.id)
            WHERE r.id LIKE 'gh-%' ORDER BY r.id,v.revision DESC
        """)
        ).all()


def test_device_grant_refresh_and_loss_of_access(lab):
    _, state, engine = lab
    now = [0]
    state["token"] = "ghu_initial_token"
    token = {
        "access_token": state["token"],
        "refresh_token": "ghr_initial_token",
        "expires_in": 300,
        "refresh_token_expires_in": 1800,
        "token_type": "bearer",
    }
    replies = iter(
        [
            {
                "device_code": "d" * 32,
                "user_code": "TEST-CODE",
                "verification_uri": VERIFY,
                "expires_in": 900,
                "interval": 5,
            },
            token,
            dict(
                token,
                access_token="ghu_rotated_token",
                refresh_token="ghr_rotated_token",
            ),
            {"error": "bad_refresh_token"},
        ]
    )
    grant = DeviceGrant(
        "synthetic-app",
        post=lambda *_: next(replies),
        clock=lambda: now[0],
        sleep=lambda n: now.__setitem__(0, now[0] + n),
    )
    grant.authorize(lambda *_: None)
    source = GitHub(REPO, 123, grant.token)
    assert poll(engine, source) == {"created": 2}
    now[0] += 250
    state["token"] = "ghu_rotated_token"
    assert poll(engine, source) == {} and len(visible()) == 2
    now[0] += 250
    requests = len(state["requests"])
    with pytest.raises(ImportFailure, match="withheld"):
        poll(engine, source)
    assert len(state["requests"]) == requests and not visible()


def test_catalog_tracks_latest_revision_and_exclusions(lab, monkeypatch):
    source, state, engine = lab
    monkeypatch.setenv("DEMO_ORG", "github-lab")
    monkeypatch.setenv("DEMO_USER", "reviewer")
    state["pages"] = [[dict(issue(4), title="Previous regional backlog")]]
    poll(engine, source)
    with TestClient(member_app()) as api:

        def search(q):
            response = api.get("/api/catalog", params={"q": q})
            response.raise_for_status()
            return [(row["id"], row["revision"]) for row in response.json()]

        assert search("regional backlog") == [("gh-304", 1)]
        state["pages"][0][0].update(
            title="Regional migration complete", updated_at="2026-05-08T00:00:00Z"
        )
        poll(engine, source)
        assert search("regional backlog") == []
        assert search("regional migration") == [("gh-304", 2)]
        assert api.post("/api/sources/github", json={"included": False}).is_success
        try:
            assert search("migration") == []
        finally:
            assert api.post("/api/sources/github", json={"included": True}).is_success


def test_http_import_edits_and_reconciliation(lab):
    source, state, engine = lab
    assert poll(engine, source) == {"created": 2}
    assert poll(engine, source) == {}
    first, second = visible()
    assert (first.id, second.id) == ("gh-304", "gh-306")
    assert first.occurred_at.day == 21 and first.source_updated_at.day == 22
    assert first.source_uri == "https://github.com/sample-lab/platform/issues/4"
    with authorized(database(), REVIEWER) as conn:
        answer = investigate(conn, REVIEWER, "Who is assigned to #4?")
        assert not answer["can_draft"]
        assert "sample-owner" in [f["text"] for f in answer["findings"]]
    assert not visible(Viewer("northstar", "maya"))
    state["pages"] = [
        [dict(issue(4), state="closed", updated_at="2026-04-01T02:00:00Z")]
    ]
    assert poll(engine, source) == {"edited": 1, "access": 1}
    (only,) = visible()
    assert only.revision == 2 and "Status: closed" in only.body
    state["pages"].append([issue(6)])
    assert poll(engine, source) == {"access": 1}
    assert visible()[1].revision == 1
    with database(admin=True).begin() as conn:
        conn.execute(
            text(
                "UPDATE sync_state SET last_success_at=now()-interval '16 minutes' WHERE org='github-lab'"
            )
        )
    assert not visible()


@pytest.mark.parametrize("code", [301, 403, 429, 503])
def test_interrupted_inventory(lab, code):
    source, state, engine = lab
    poll(engine, source)
    state["pages"][0][0]["title"] = "Uncommitted edit"
    state["fail"] = [code] * 3
    with pytest.raises(ImportFailure, match="withheld") as error:
        poll(engine, source)
    assert "hidden" not in str(error.value) and not visible()
    state["fail"] = [502]
    assert poll(engine, source) == {"edited": 1}
    assert visible()[0].revision == 2


def test_repository_binding_and_duplicate_pages(lab):
    source, state, engine = lab
    poll(engine, source)
    with pytest.raises(ImportFailure, match="bound"):
        poll(engine, GitHub(REPO, 124, "synthetic"))
    assert len(visible()) == 2
    state["meta"]["id"] = 125
    with pytest.raises(ImportFailure):
        poll(engine, source)
    assert not visible()
    state["meta"]["id"] = 123
    state["pages"][1] = [issue(4)]
    with pytest.raises(ImportFailure):
        poll(engine, source)
    assert not visible()


def test_superseded_poll(lab, monkeypatch):
    source, state, engine = lab
    original = source.inventory

    def delayed():
        stale = original()
        state["pages"] = [[issue(8)]]
        poll(engine, GitHub(REPO, 123, "synthetic"))
        return stale

    monkeypatch.setattr(source, "inventory", delayed)
    with pytest.raises(ImportFailure, match="Superseded"):
        poll(engine, source)
    assert [r.id for r in visible()] == ["gh-308"]


def test_initial_failure_health_only_visible_to_lab(lab):
    source, state, engine = lab
    state["fail"] = [403]
    with pytest.raises(ImportFailure):
        poll(engine, source)
    query = text("SELECT status FROM sync_state WHERE org='github-lab'")
    with authorized(database(), REVIEWER) as conn:
        assert conn.scalar(query) == "failed"
    for denied in (Viewer("northstar", "maya"), Viewer("github-lab", "unknown")):
        with authorized(database(), denied) as conn:
            assert conn.scalar(query) is None
    assert not visible()


def test_fixture_resume_requires_a_successful_binding(lab):
    from synapse.github_sync import pinned_fixture

    source, state, engine = lab
    with pytest.raises(ValueError):
        pinned_fixture(engine)
    state["fail"] = [403]
    with pytest.raises(ImportFailure):
        poll(engine, source)
    with pytest.raises(ValueError):
        pinned_fixture(engine)
    poll(engine, source)
    assert pinned_fixture(engine) == (REPO, 123)
