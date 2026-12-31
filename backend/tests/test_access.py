"""Exercise a fresh migrated database under a real non-owner reader role."""

import pytest
from conftest import member_app as create_app
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from synapse.bootstrap import prepare
from synapse.db import Viewer, authorized, database

pytestmark = pytest.mark.usefixtures("cluster")


def client(patch, user="maya", org="northstar"):
    patch.setenv("DEMO_ORG", org)
    patch.setenv("DEMO_USER", user)
    return TestClient(create_app())


def test_support_snapshot(monkeypatch):
    with client(monkeypatch) as api:
        assert api.get("/api/me").json()["organization"] == "Northstar"
        response = api.get("/api/evidence?org=meridian", headers={"X-User": "sarah"})
        assert response.status_code == 200
        rows = response.json()
        assert len(rows) == 9
        assert rows[0]["id"] == "acme-report"
        assert {row["provider"] for row in rows} == {"github", "slack"}
        assert "ORCHID" not in response.text and "CYPRESS" not in response.text
        assert "no-store" in response.headers["cache-control"]
        assert api.get("/api/evidence/acme-report").json() == rows[0]
        forbidden = api.get("/api/evidence/internal-review")
        missing = api.get("/api/evidence/missing")
        assert forbidden.status_code == missing.status_code == 404
        assert forbidden.content == missing.content


@pytest.mark.parametrize(
    "org,user,count,marker",
    [
        ("northstar", "sarah", 10, "ORCHID-77"),
        ("meridian", "maya", 1, "CYPRESS-09"),
        ("northstar", "noah", 5, "Saved view"),
    ],
)
def test_viewers(monkeypatch, org, user, count, marker):
    with client(monkeypatch, user, org) as api:
        response = api.get("/api/evidence")
        assert len(response.json()) == count
        assert marker in response.text
        if org == "meridian":
            assert "Acme" not in response.text
        if user == "noah":
            assert api.get("/api/evidence/platform-1842").status_code == 404


def test_no_membership(monkeypatch):
    with client(monkeypatch, "sarah", "meridian") as api:
        assert api.get("/api/me").status_code == 403
        assert api.get("/api/evidence").json() == []


def test_reader_cannot_write_or_retain_context():
    reader = database()
    query = text("SELECT count(*) FROM resource_versions")
    with authorized(reader, Viewer("meridian", "maya")) as conn:
        assert conn.scalar(query) == 1
    with reader.connect() as conn:
        assert conn.scalar(query) == 0
    with authorized(reader, Viewer("northstar", "maya")) as conn:
        assert conn.scalar(query) == 9
    with (
        pytest.raises(ProgrammingError),
        authorized(reader, Viewer("northstar", "maya")) as conn,
    ):
        conn.execute(text("DELETE FROM resources"))


def test_foreign_membership_rejected():
    with pytest.raises(IntegrityError), database(admin=True).begin() as conn:
        conn.execute(
            text("INSERT INTO access_grants VALUES ('meridian','sarah','acme-report')")
        )


def test_revocation_deletion_and_restart(monkeypatch):
    admin = database(admin=True)
    with client(monkeypatch) as api:
        with admin.begin() as conn:
            conn.execute(
                text("""DELETE FROM access_grants
                WHERE org='northstar' AND resource_id='acme-report' AND user_id='maya'""")
            )
            conn.execute(
                text("""UPDATE resources SET deleted_at=now()
                WHERE org='northstar' AND id='platform-1842'""")
            )
        try:
            prepare()
            for key in ["platform-1842", "acme-report"]:
                assert api.get(f"/api/evidence/{key}").status_code == 404
            assert len(api.get("/api/evidence").json()) == 7
        finally:
            with admin.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO access_grants VALUES ('northstar','maya','acme-report')"
                    )
                )
                conn.execute(
                    text("""UPDATE resources SET deleted_at=NULL
                    WHERE org='northstar' AND id='platform-1842'""")
                )


def test_only_latest_version_is_returned(monkeypatch):
    admin = database(admin=True)
    with client(monkeypatch) as api:
        with admin.begin() as conn:
            conn.execute(
                text("""INSERT INTO resource_versions
                (org, resource_id, revision, occurred_at, author, title, body)
                SELECT org, resource_id, 2, occurred_at, author, title, 'Edited content'
                FROM resource_versions WHERE org='northstar' AND resource_id='beacon-report'""")
            )
        try:
            response = api.get("/api/evidence/beacon-report")
            assert response.json()["body"] == "Edited content"
            assert response.json()["revision"] == 2
            rows = api.get("/api/evidence").json()
            assert [r for r in rows if r["id"] == "beacon-report"] == [response.json()]
        finally:
            with admin.begin() as conn:
                conn.execute(text("DELETE FROM resource_versions WHERE revision = 2"))
