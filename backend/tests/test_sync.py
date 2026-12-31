"""Exercise ingestion with committed PostgreSQL transactions and real reader policies."""

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest
from conftest import member_app as create_app
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from synapse.bootstrap import prepare
from synapse.connectors.fixtures import recordings
from synapse.connectors.types import Cursor
from synapse.db import Viewer, authorized, database, ingest_database
from synapse.sync import ImportFailure, sync_page

pytestmark = pytest.mark.usefixtures("cluster")


def feed(provider):
    return next(
        x for x in recordings() if x.org == "northstar" and x.provider == provider
    )


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    monkeypatch.setenv("DEMO_ORG", "northstar")
    monkeypatch.setenv("DEMO_USER", "maya")
    admin = database(admin=True)
    with admin.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE sync_events,sync_state,resources,access_grants,resource_versions,catalog_terms"
            )
        )
    prepare()
    yield
    admin.dispose()


def count(table):
    with database(admin=True).connect() as conn:
        return conn.scalar(
            text(
                f"SELECT count(*) FROM {table} WHERE org IN ('northstar','solstice','meridian')"
            )
        )


def state(provider):
    with database(admin=True).connect() as conn:
        return conn.execute(
            text("""
            SELECT cursor_pos,status,error_code FROM sync_state
            WHERE org='northstar' AND provider=:provider
        """),
            {"provider": provider},
        ).one()


def test_history_then_incremental_and_restart(monkeypatch):
    engine = ingest_database()
    slack, github = feed("slack"), feed("github")
    assert count("resources") == count("sync_events") == 15
    assert sync_page(engine, slack, 1).status == "partial"
    with TestClient(create_app()) as api:
        assert count("resources") == 16
        assert api.get("/api/evidence/lumen-duplicate").status_code == 404
        assert api.get("/api/evidence/hook-report").status_code == 404
        assert api.get("/api/evidence/platform-1842").status_code == 200
        prepare()
        assert state("slack") == (8, "partial", None)
        assert sync_page(engine, slack, 10).results == {
            "edited": 1,
            "deleted": 1,
            "access": 1,
        }
        assert sync_page(engine, github, 10).results == {"edited": 1, "access": 1}
        assert api.get("/api/evidence/lumen-duplicate").status_code == 404
        for key in ("platform-1842", "hook-report"):
            record = api.get("/api/evidence/" + key).json()
            assert record["revision"] == 2
            assert record["occurred_at"] != record["source_updated_at"]
        assert api.get("/api/evidence/beacon-report").status_code == 200
    prepare()
    assert sync_page(engine, slack, 10).results == {}
    assert sync_page(engine, github, 10).results == {}
    assert count("resources") == 16
    assert count("resource_versions") == 18
    assert count("sync_events") == 21
    monkeypatch.setenv("DEMO_USER", "noah")
    with TestClient(create_app()) as api:
        assert api.get("/api/evidence/beacon-report").status_code == 404
        assert api.get("/api/evidence/beacon-closed").status_code == 404
        assert api.get("/api/evidence/lumen-duplicate").status_code == 404


def test_process_death_mid_page():
    # Abruptly exit after the first write and receipt, before commit or cleanup.
    program = """
import os
import synapse.sync as sync
from synapse.connectors.fixtures import recordings
from synapse.db import ingest_database
original=sync.apply_change
def crash(*args):
    assert original(*args) == 'edited'
    os._exit(71)
sync.apply_change=crash
sync.sync_page(ingest_database(),next(s for s in recordings() if s.provider=='github'),2)
"""
    result = subprocess.run([sys.executable, "-c", program], check=False, timeout=15)
    assert result.returncode == 71
    assert state("github") == (3, "ready", None)
    assert count("sync_events") == count("resource_versions") == 15
    assert sync_page(ingest_database(), feed("github"), 10).results == {
        "edited": 1,
        "access": 1,
    }
    assert count("resource_versions") == 16


def test_malformed_grant_rolls_back_whole_page_and_recovers(tmp_path):
    github = feed("github")
    bad = tmp_path / "invalid.jsonl"
    bad.write_text(github.updates.read_text().replace('"maya"', '"unknown-private-id"'))
    engine = ingest_database()
    with pytest.raises(ImportFailure) as exc:
        sync_page(engine, replace(github, updates=bad), 2)
    assert "unknown-private-id" not in str(exc.value)
    assert state("github") == (3, "failed", "IntegrityError")
    assert count("sync_events") == count("resource_versions") == 15
    with TestClient(create_app()) as api:
        health = api.get("/api/sources").json()
        assert health[0]["status"] == "failed"
        assert api.get("/api/evidence/platform-1842").status_code == 404
        assert all(x["provider"] == "slack" for x in api.get("/api/evidence").json())
        assert set(health[0]) == {
            "provider",
            "status",
            "last_success_at",
            "last_attempt_at",
            "mode",
            "included",
            "expired",
        }
    assert sync_page(engine, github, 2).status == "ready"
    assert state("github") == (5, "ready", None)
    with TestClient(create_app()) as api:
        assert api.get("/api/evidence/platform-1842").json()["revision"] == 2


def test_duplicate_receipts_conflict_and_noop_edit(tmp_path):
    github = feed("github")
    engine = ingest_database()
    sync_page(engine, github, 2)
    updates = tmp_path / "redelivery.jsonl"
    original = github.updates.read_text()
    edit = json.loads(original.splitlines()[0])
    updates.write_text(
        original * 2 + json.dumps({**edit, "delivery_id": "new-id"}) + "\n"
    )
    replay = replace(github, updates=updates)
    assert sync_page(engine, replay, 5).results == {"duplicate": 2, "unchanged": 1}
    assert count("resource_versions") == 16
    edit["issue"]["body"] = "wrong content under same event ID"
    updates.write_text(updates.read_text() + json.dumps(edit) + "\n")
    with pytest.raises(ImportFailure):
        sync_page(engine, replay, 1)
    assert state("github") == (8, "failed", "ValueError")
    assert count("resource_versions") == 16


def test_importers_serialize_per_source():
    engine = ingest_database()
    with ThreadPoolExecutor(max_workers=2) as pool:
        reports = list(
            pool.map(lambda _: sync_page(engine, feed("slack"), 2), range(2))
        )
    assert sorted(r.cursor for r in reports) == [9, 11]
    assert count("sync_events") == 19
    assert count("resource_versions") == 17


def test_source_and_role_boundaries(monkeypatch):
    monkeypatch.setenv("DEMO_ORG", "meridian")
    with TestClient(create_app()) as api:
        assert [s["provider"] for s in api.get("/api/sources").json()] == ["slack"]
    with (
        pytest.raises(ProgrammingError),
        authorized(database(), Viewer("northstar", "maya")) as conn,
    ):
        conn.execute(text("SELECT * FROM sync_events"))
    with pytest.raises(ProgrammingError), ingest_database().begin() as conn:
        conn.execute(text("DELETE FROM resource_versions"))
    with authorized(ingest_database(), Viewer("meridian", "maya")) as conn:
        assert conn.scalar(text("SELECT count(*) FROM sync_events")) == 1


def test_reject_changed_prefix_and_cross_tenant_fixture(tmp_path):
    source = feed("slack")
    changed = tmp_path / "history.jsonl"
    changed.write_text(source.history.read_text().replace("Acme", "Other"))
    with pytest.raises(ImportFailure):
        sync_page(ingest_database(), replace(source, history=changed), 5)
    assert state("slack") == (7, "failed", "ValueError")
    with pytest.raises(ValueError, match="team"):
        replace(source, org="meridian").page(Cursor(), 1)
    with pytest.raises(ValueError, match="owner"):
        replace(feed("github"), org="meridian").page(Cursor(), 1)


def test_zero_readers_and_stale_grant_cannot_restore_access(tmp_path):
    github = feed("github")
    event = json.loads(github.updates.read_text().splitlines()[-1])
    event["readers"] = []
    path = tmp_path / "updates.jsonl"
    path.write_text(json.dumps(event) + "\n")
    changes = replace(github, updates=path)
    engine = ingest_database()
    assert sync_page(engine, changes, 1).results == {"access": 1}
    with TestClient(create_app()) as api:
        assert api.get("/api/evidence/beacon-closed").status_code == 404
    stale = {
        **event,
        "delivery_id": "stale",
        "delivered_at": "2026-04-08T00:00:00Z",
        "readers": ["maya"],
    }
    path.write_text(path.read_text() + json.dumps(stale) + "\n")
    with pytest.raises(ImportFailure):
        sync_page(engine, changes, 1)
    assert state("github") == (4, "failed", "ValueError")
    with database(admin=True).connect() as conn:
        assert (
            conn.scalar(
                text(
                    "SELECT count(*) FROM access_grants WHERE resource_id='beacon-closed'"
                )
            )
            == 0
        )


def test_import_adopts_existing_resources_without_restoring_permissions():
    with database(admin=True).begin() as conn:
        conn.execute(text("TRUNCATE sync_events,sync_state"))
        conn.execute(
            text(
                "DELETE FROM access_grants WHERE user_id='maya' AND resource_id='platform-1842'"
            )
        )
        conn.execute(
            text("UPDATE resources SET deleted_at=now() WHERE id='hook-report'")
        )
    prepare()
    assert count("resource_versions") == 15
    with database(admin=True).connect() as conn:
        assert (
            conn.scalar(
                text(
                    "SELECT count(*) FROM sync_events WHERE result='adopted' AND org IN ('northstar','solstice','meridian')"
                )
            )
            == 15
        )
    with TestClient(create_app()) as api:
        for key in ("platform-1842", "hook-report"):
            assert api.get("/api/evidence/" + key).status_code == 404
