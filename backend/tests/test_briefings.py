import pytest
from conftest import member_app
from fastapi.testclient import TestClient
from sqlalchemy import text
from synapse.db import database

pytestmark = pytest.mark.usefixtures("cluster")


def test_private_agenda(monkeypatch):
    with TestClient(member_app()) as api:
        plan = next(
            p
            for p in api.get("/api/briefs").json()
            if p["case_name"].startswith("Acme")
        )
        assert "internal-review" not in plan["evidence"]
        for t in plan["topics"]:
            doc = api.get("/api/evidence/" + t["id"]).json()
            assert doc["revision"] == t["revision"] and doc["body"][
                t["start"] :
            ].startswith(t["quote"])
        request = {k: plan[k] for k in ("case_name", "evidence", "revision")}
        request["selected"] = ["internal-review"]
        assert api.post("/api/briefs", json=request).status_code == 422
        request["selected"] = ["acme-report", "platform-1842"]
        assert api.post("/api/briefs", json=request).json() == {"revision": 1}
        assert api.post("/api/briefs", json=request).status_code == 409
        assert (
            next(p for p in api.get("/api/briefs").json() if p["saved_at"])["selected"]
            == request["selected"]
        )
        monkeypatch.setenv("DEMO_USER", "sarah")
        with TestClient(member_app()) as second:
            assert all(p["revision"] == 0 for p in second.get("/api/briefs").json())
        with database(admin=True).begin() as conn:
            conn.execute(
                text(
                    "DELETE FROM access_grants WHERE org='northstar' AND user_id='maya' AND resource_id='platform-1842'"
                )
            )
        stale = api.get("/api/briefs")
        assert "platform-1842" not in stale.text
        assert any(p["stale"] and not p["saved_at"] for p in stale.json())
        request["revision"] = 1
        assert api.post("/api/briefs", json=request).status_code == 409
