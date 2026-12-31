import subprocess
import sys
from uuid import uuid4

import pytest
from conftest import member_app as create_app
from fastapi.testclient import TestClient
from sqlalchemy import text
from synapse import worker
from synapse.db import database, workflow_database

pytestmark = pytest.mark.usefixtures("cluster")
HEADERS = {"X-Synapse-Action": "review"}


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("DEMO_ORG", "northstar")
    monkeypatch.setenv("DEMO_USER", "maya")
    with database(admin=True).begin() as conn:
        conn.execute(text("TRUNCATE runs,run_events,sandbox_comments"))
    with TestClient(create_app(), headers=HEADERS) as client:
        yield client


def proposal():
    return {"id": str(uuid4()), "evidence": {"acme-report": 1, "platform-1842": 1}}


def draft(api):
    data = proposal()
    for _ in range(2):
        assert api.post("/api/workflows", json=data).status_code == 201
    return latest(api)


def latest(api):
    rows = api.get("/api/workflows").json()
    assert len(rows) == 1
    return rows[0]


def decide(api, run, action="approve", **extra):
    return api.post(
        "/api/workflows/" + run["id"],
        json=dict(
            action=action, revision=run["revision"], digest=run["digest"], **extra
        ),
    )


def test_edit_revokes_approval(api):
    engine = workflow_database(True)
    run = draft(api)
    assert not worker.tick(engine)
    assert decide(api, run, body="sneak edit").status_code == 422
    assert decide(api, run).status_code == 200
    assert decide(api, run).status_code == 409
    assert (
        decide(api, run, "edit", body="Request updated session IDs").status_code == 200
    )
    assert decide(api, run).status_code == 409
    assert not worker.tick(engine)
    changed = latest(api)
    assert changed["state"] == "review" and changed["revision"] == 2
    assert decide(api, changed).status_code == 200
    assert worker.tick(engine) and not worker.tick(engine)
    final = latest(api)
    assert final["state"] == "completed" and final["receipt"]
    with database(admin=True).connect() as conn:
        assert (
            conn.scalar(text("SELECT body FROM sandbox_comments"))
            == "Request updated session IDs"
        )


def test_crash_after_destination_commit(api):
    run = draft(api)
    assert decide(api, run).status_code == 200
    code = """
import os
from synapse.worker import claim, dispatch
from synapse.db import workflow_database
engine=workflow_database(True)
assert dispatch(engine,claim(engine))=='completed'
os._exit(72)
"""
    proc = subprocess.run([sys.executable, "-c", code], timeout=15, check=False)
    assert proc.returncode == 72
    engine = workflow_database(True)
    assert not worker.tick(engine)
    with database(admin=True).begin() as conn:
        receipt = conn.scalar(text("SELECT receipt FROM sandbox_comments"))
        assert receipt
        conn.execute(text("UPDATE runs SET available_at=now()"))
    assert worker.tick(engine)
    final = latest(api)
    assert final["attempts"] == 2 and final["receipt"] == str(receipt)
    assert final["state"] == "completed"
    with database(admin=True).connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM sandbox_comments")) == 1


@pytest.mark.parametrize("action", ["cancel", "reject"])
def test_stop(api, action):
    run = draft(api)
    assert decide(api, run, action).status_code == 200
    assert decide(api, run).status_code == 409
    assert not worker.tick(workflow_database(True))


def test_retry_exhaustion(api, monkeypatch):
    run = draft(api)
    decide(api, run)

    def outage(*args):
        raise TimeoutError

    monkeypatch.setattr(worker, "dispatch", outage)
    engine = workflow_database(True)
    for attempt in range(4):
        assert worker.tick(engine)
        assert not worker.tick(engine)
        with database(admin=True).begin() as conn:
            conn.execute(text("UPDATE runs SET available_at=now()"))
    assert latest(api)["state"] == "failed"


def test_privileges(api, monkeypatch):
    run = draft(api)
    monkeypatch.setenv("DEMO_USER", "noah")
    with TestClient(create_app(), headers=HEADERS) as other:
        assert other.get("/api/workflows").json() == []
        assert other.post("/api/workflows", json=proposal()).status_code == 403
        assert decide(other, run).status_code == 404
    assert (
        api.post(
            "/api/workflows", json={**proposal(), "destination": "public"}
        ).status_code
        == 422
    )
    assert (
        api.post(
            "/api/workflows", json=proposal(), headers={"X-Synapse-Action": "bad"}
        ).status_code
        == 403
    )


@pytest.mark.parametrize(
    "change",
    [
        "DELETE FROM access_grants WHERE resource_id='acme-report' AND user_id='sarah'",
        "INSERT INTO access_grants VALUES ('northstar','noah','platform-1842')",
        "UPDATE sync_state SET status='failed' WHERE org='northstar' AND provider='slack'",
    ],
)
def test_access_and_audience_drift(api, change):
    run = draft(api)
    assert decide(api, run).status_code == 200
    admin = database(admin=True)
    with admin.begin() as conn:
        conn.execute(text(change))
    try:
        worker.tick(workflow_database(True))
        redacted = latest(api)
        assert redacted["state"] == "stale" and "body" not in redacted
        with admin.connect() as conn:
            assert conn.scalar(text("SELECT count(*) FROM sandbox_comments")) == 0
    finally:
        with admin.begin() as conn:
            conn.execute(
                text(
                    "DELETE FROM access_grants WHERE user_id='noah' AND resource_id='platform-1842'"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO access_grants VALUES ('northstar','sarah','acme-report') ON CONFLICT DO NOTHING"
                )
            )
            conn.execute(text("UPDATE sync_state SET status='ready'"))


def test_stale_revision_after_approval(api):
    run = draft(api)
    assert decide(api, run).status_code == 200
    admin = database(admin=True)
    with admin.begin() as conn:
        conn.execute(
            text("""
           INSERT INTO resource_versions(org,resource_id,revision,occurred_at,author,title,body,assertions)
           SELECT org,resource_id,2,occurred_at,author,title,body || ' Updated.',assertions
           FROM resource_versions WHERE org='northstar' AND resource_id='acme-report'
        """)
        )
    try:
        assert worker.tick(workflow_database(True))
        assert latest(api)["state"] == "stale"
        assert "body" not in latest(api)
    finally:
        with admin.begin() as conn:
            conn.execute(
                text(
                    "DELETE FROM resource_versions WHERE resource_id='acme-report' AND revision=2"
                )
            )


def test_tampered_payload_is_never_dispatched(api):
    run = draft(api)
    decide(api, run)
    with database(admin=True).begin() as conn:
        conn.execute(text("UPDATE runs SET body='tampered'"))
    assert worker.tick(workflow_database(True))
    assert latest(api)["state"] == "failed"
    assert latest(api)["receipt"] is None


def test_excluded_source_blocks_dispatch(api):
    run = draft(api)
    assert decide(api, run).status_code == 200
    assert api.post("/api/sources/slack", json={"included": False}).status_code == 200
    try:
        assert worker.tick(workflow_database(True))
        result = latest(api)
        assert result["state"] == "stale" and "body" not in result
        with database(admin=True).connect() as conn:
            assert conn.scalar(text("SELECT count(*) FROM sandbox_comments")) == 0
    finally:
        api.post("/api/sources/slack", json={"included": True})


def test_recover_destination_after_backup(api, monkeypatch):
    """Restore only a disposable test database. Never retain sessions or member keys."""
    import os

    assert os.environ["SYNAPSE_DB_NAME"].startswith("test_synapse_")
    run = draft(api)
    assert decide(api, run).status_code == 200
    engine = workflow_database(True)
    assert worker.dispatch(engine, worker.claim(engine)) == "completed"
    with database(admin=True).connect() as conn:
        receipt = conn.scalar(text("SELECT receipt FROM sandbox_comments"))
        assert receipt
    env = {
        "PATH": os.environ["PATH"],
        "PGHOST": os.environ["SYNAPSE_DB_HOST"],
        "PGUSER": "synapse_admin",
        "PGPASSWORD": os.environ["ADMIN_PASSWORD"],
    }
    snapshot = subprocess.run(
        [
            "pg_dump",
            "-Fc",
            "--exclude-table-data=browser_sessions",
            "--exclude-table-data=access_keys",
            "--exclude-table-data=worker_heartbeat",
            "-d",
            os.environ["SYNAPSE_DB_NAME"],
        ],
        env=env,
        stdout=subprocess.PIPE,
        check=True,
        timeout=60,
    )
    recovered = "test_restore_" + uuid4().hex
    with (
        database(admin=True)
        .connect()
        .execution_options(isolation_level="AUTOCOMMIT") as control
    ):
        control.exec_driver_sql(f"CREATE DATABASE {recovered}")
        try:
            subprocess.run(
                [
                    "pg_restore",
                    "--exit-on-error",
                    "--single-transaction",
                    "-d",
                    recovered,
                ],
                input=snapshot.stdout,
                env=env,
                check=True,
                timeout=60,
            )
            monkeypatch.setenv("SYNAPSE_DB_NAME", recovered)
            with database(admin=True).begin() as conn:
                for table in ("browser_sessions", "access_keys"):
                    assert not conn.scalar(text(f"SELECT count(*) FROM {table}"))
                conn.execute(text("INSERT INTO worker_heartbeat VALUES (true,'epoch')"))
                conn.execute(text("UPDATE runs SET available_at=now()"))
            recovered_worker = workflow_database(True)
            assert worker.tick(recovered_worker)
            assert not worker.tick(recovered_worker)
            with TestClient(create_app()) as restored:
                final = latest(restored)
                assert final["state"] == "completed" and final["receipt"] == str(
                    receipt
                )
                assert restored.get("/api/evidence/internal-review").status_code == 404
                assert restored.get("/api/catalog", params={"q": "ORCHID"}).json() == []
            with database(admin=True).connect() as conn:
                assert conn.scalar(text("SELECT count(*) FROM sandbox_comments")) == 1
        finally:
            control.exec_driver_sql(f"DROP DATABASE {recovered} WITH (FORCE)")
