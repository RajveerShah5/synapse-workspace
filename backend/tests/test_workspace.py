from datetime import UTC, datetime

import pytest
from conftest import member_app
from fastapi.testclient import TestClient
from sqlalchemy import text
from synapse.business import compare
from synapse.connectors import online
from synapse.connectors.types import Content
from synapse.db import database, ingest_database, workflow_database
from synapse.intake import refresh
from synapse.sync import ImportFailure
from synapse.worker import expire

pytestmark = pytest.mark.usefixtures("cluster")


def member(monkeypatch, user="lee", org="summit"):
    monkeypatch.setenv("DEMO_ORG", org)
    monkeypatch.setenv("DEMO_USER", user)
    return TestClient(member_app())


def investigate(client, question="What changed in Atlas revenue?"):
    response = client.post("/api/investigate", json={"question": question})
    response.raise_for_status()
    result = response.json()
    sources = {s["id"]: s for s in result["sources"]}
    for f in result["findings"]:
        source = sources[f["source"]]
        assert source["revision"] == f["revision"]
        assert f["text"] in f["quote"] == source["body"][f["start"] : f["end"]]
    assert not result["can_draft"]
    return result


def test_project_boundaries(monkeypatch):
    with member(monkeypatch) as lee:
        data = investigate(lee)
        assert len(data["sources"]) == 8
        assert data["analysis"]["totals"]["change"] == -24000
        assert data["analysis"]["totals"]["percent"] == "-20.0"
        assert data["analysis"]["teams"] == ["Billing", "Finance"]
        assert data["analysis"]["decisions"] == 2
        assert "cannot establish" in str(data["uncertainty"])
        assert not investigate(lee, "What is revenue for Orbit?")["sources"]
        impact = investigate(lee, "Which teams are affected by Atlas?")
        assert impact["analysis"]["totals"] is None and "120000" not in str(impact)
        assert any(
            a["rule"] == "policy" for a in lee.get("/api/overview").json()["alerts"]
        )
        assert lee.post("/api/sources/notion", json={"included": False}).is_success
        try:
            assert not any(
                a["rule"] == "policy" for a in lee.get("/api/overview").json()["alerts"]
            )
            assert investigate(lee)["analysis"]["decisions"] == 1
        finally:
            lee.post("/api/sources/notion", json={"included": True})
    with member(monkeypatch, "kai") as kai:
        data = investigate(kai)
        assert data["analysis"]["totals"] is None
        assert len(data["sources"]) == 6
        for route in ("evidence", "overview", "briefs", "history"):
            response = kai.get("/api/" + route)
            assert response.is_success
            for term in (
                "120000",
                "96000",
                "Invoice discrepancies",
                "atlas-gmail",
                "atlas-ledger",
            ):
                assert term not in response.text and term not in str(data)
        for method in ("vector", "keyword", "hybrid", "graph", "structured"):
            result = kai.post(
                "/api/search", json={"question": "invoice revenue", "strategy": method}
            )
            assert (
                result.is_success
                and "120000" not in result.text
                and "atlas-gmail" not in result.text
            )


def test_project_questions_in_plain_language(monkeypatch):
    with member(monkeypatch) as lee:
        review = investigate(lee, "What should we do about Atlas?")
        assert review["analysis"]["decisions"] == 2
        assert "conflicting" in review["recommendation"]
        excerpts = investigate(lee, "Tell me about Atlas")
        assert excerpts["findings"]
        assert all(
            not f["text"].startswith(("Project:", "Customer:", "Meeting:"))
            for f in excerpts["findings"]
        )
        assert "Pause renewals" not in str(excerpts["findings"])
        question = "How much money did we lose on Atlas in April?"
        result = investigate(lee, question)
        assert "Profit or loss is unknown" in str(result["uncertainty"])
        assert result["analysis"]["totals"]["change"] == -24000
    with member(monkeypatch, "kai") as kai:
        limited = investigate(kai, question)
        assert limited["analysis"]["totals"] is None and "120000" not in str(limited)


def test_ambiguous_ledger():
    assert compare({"2026-01": {1, 2}, "2026-02": {3}}) is None
    assert compare({"2026-01": {0}, "2026-02": {3}})["percent"] is None


def test_history_is_private_and_expires(monkeypatch):
    with member(monkeypatch) as lee:
        payload = {
            "question": "Why did Atlas revenue change?",
            "sources": {"atlas-ledger": 1},
        }
        reply = lee.post("/api/history", json=payload)
        reply.raise_for_status()
        assert reply.json() == lee.post("/api/history", json=payload).json()
        path = "/api/history/" + reply.json()["id"]
        assert lee.post(path, json={"outcome": "helpful"}).is_success
        assert lee.get("/api/history").json()[0]["outcome"] == "helpful"
        with member(monkeypatch, "kai") as kai:
            assert not kai.get("/api/history").json()
            assert kai.post(path, json={"outcome": "incomplete"}).status_code == 404
            assert kai.post("/api/history", json=payload).status_code == 409
            kai.post(path + "/remove", json={})
        assert lee.post("/api/sources/ledger", json={"included": False}).is_success
        try:
            assert not lee.get("/api/history").json()
            assert lee.post(path, json={"outcome": "incorrect"}).status_code == 404
        finally:
            lee.post("/api/sources/ledger", json={"included": True})
        assert len(lee.get("/api/history").json()) == 1
        with database(admin=True).begin() as conn:
            conn.execute(
                text("UPDATE saved_questions SET created_at=now()-interval '31 days'")
            )
        assert not lee.get("/api/history").json()
        expire(workflow_database(True))
        with database(admin=True).begin() as conn:
            assert not conn.scalar(text("SELECT count(*) FROM saved_questions"))


def test_drive_and_slack_contracts(monkeypatch):
    metadata = {
        "id": "file123",
        "name": "Synapse-Atlas-fixture.txt",
        "mimeType": "text/plain",
        "shared": False,
        "trashed": False,
        "modifiedTime": "2026-05-04T12:00:00Z",
        "version": "1",
    }
    body = "Project: Atlas\nSynthetic test fixture."
    responses = [
        metadata,
        body,
        metadata,
        metadata,
        body,
        metadata | {"version": "2"},
        metadata | {"shared": True},
    ]
    monkeypatch.setattr(online, "request", lambda *a, **kw: responses.pop(0))
    assert online.drive("file123", "token")[0].content.body == body
    for _ in range(2):
        with pytest.raises(ValueError):
            online.drive("file123", "token")
    channel = {
        "ok": True,
        "channel": {
            "id": "C000001",
            "name": "synapse-fixture-lab",
            "is_private": True,
            "is_member": True,
            "is_shared": False,
            "is_archived": False,
        },
    }
    first = {
        "ok": True,
        "messages": [{"ts": "1739900342.000001", "text": body}],
        "response_metadata": {"next_cursor": "two"},
    }
    last = {"ok": True, "messages": [{"ts": "1739900342.000002", "text": body}]}
    responses.extend(
        [
            channel,
            first,
            last,
            channel,
            channel,
            first,
            first,
            channel,
            {"ok": True, "messages": [{"ts": "1739900342.000001", "text": "Unmarked"}]},
        ]
    )
    assert len(online.slack("C000001", "token")) == 2
    for _ in range(2):
        with pytest.raises(ValueError):
            online.slack("C000001", "token")


def test_snapshot_failure_recovery_and_revoke(monkeypatch):
    engine = ingest_database()
    doc = online.Document(
        "sandbox",
        datetime.now(UTC),
        Content(
            title="Synthetic test", body="Synthetic test fixture.", author="Fixture"
        ),
        "fixture://lab",
    )

    def poll(docs):
        return refresh(engine, "drive", "sandbox", lambda: docs)

    with member(monkeypatch, "reviewer", "intake") as lab:
        assert poll([doc])["changes"] == 1
        assert poll([doc])["changes"] == 0
        assert len(lab.get("/api/evidence").json()) == 1
        with pytest.raises(ImportFailure):
            poll([doc, doc])
        assert not lab.get("/api/evidence").json()
        assert poll([])["changes"] == 1
        assert not lab.get("/api/evidence").json()
        assert poll([doc])["changes"] == 1
        assert len(lab.get("/api/evidence").json()) == 1
        with database(admin=True).begin() as conn:
            conn.execute(
                text(
                    "UPDATE sync_state SET last_success_at=now()-interval '16 minutes' WHERE org='intake'"
                )
            )
        assert not lab.get("/api/evidence").json()
        assert lab.get("/api/sources").json()[0]["expired"]


def test_replan_without_widening_access(monkeypatch):
    from synapse.models import Ollama

    monkeypatch.setattr(
        Ollama,
        "plan",
        lambda *_: ({"dependencies": False, "decisions": True}, {"name": "test"}),
    )
    with member(monkeypatch, "maya", "northstar") as api:
        response = api.post(
            "/api/investigate",
            json={
                "question": "Acme Salesforce sync failed again",
                "plan_with_model": True,
            },
        )
        data = response.json()
        assert response.is_success and data["sources"] and not data["can_draft"]
        assert "Discarded suggestions" in str(data["trace"])
        retry = api.post(
            "/api/investigate",
            json={
                "question": "Previous Acme Salesforce sync failure",
                "plan_with_model": True,
            },
        ).json()
        assert "Retried once" in str(retry["trace"])
        assert (
            retry["sources"] and not retry["can_draft"] and not retry["recommendation"]
        )
        assert "ORCHID" not in response.text
        explicit = api.post(
            "/api/investigate",
            json={"question": "What was decided for Unknown?", "plan_with_model": True},
        )
        assert not explicit.json()["sources"] and "Retried once" not in explicit.text


def test_clear_is_scoped(monkeypatch):
    with member(monkeypatch) as lee, member(monkeypatch, "kai") as kai:
        for api in (lee, kai):
            api.post(
                "/api/history",
                json={"question": "Atlas status", "sources": {"atlas-721": 1}},
            ).raise_for_status()
        lee.post("/api/history/clear", json={}).raise_for_status()
        assert (
            not lee.get("/api/history").json()
            and len(kai.get("/api/history").json()) == 1
        )
        kai.post("/api/history/clear", json={}).raise_for_status()


@pytest.mark.parametrize(
    "question",
    [
        "Revenue from December to January",  # overlapping years without qualification
        "Revenue for March and May 2026",  # absent month
        "Revenue for Jan 2026 and Mar 2026 and Apr 2026",
        "Revenue in Q1 2026",
        "Revenue on January 20, 2026",
        "Revenue for 2026-01-10",
        "Revenue from April 2026 to February 2026",
    ],
)
def test_unsupported_period_does_not_fall_back_to_latest(question):
    assert (
        compare(
            {"2025-12": {10}, "2026-01": {15}, "2026-02": {18}, "2026-04": {32}},
            question,
        )
        is None
    )


def test_named_periods_and_ambiguity():
    amounts = {"2025-12": {40}, "2026-01": {50}, "2026-02": {1, 2}, "2026-03": {0}}
    assert compare(amounts, "Revenue in Jan 2026")["percent"] == "25.0"
    assert compare(amounts, "Compare 2025-12 and 2026-03")["change"] == -40
    assert compare(amounts, "Revenue in Mar 2026") is None
    assert compare(amounts, "Revenue for January") is None
    assert compare({"2026-01": {10}, "2026-03": {40}}, "Revenue in March") is None


def test_project_scope_and_revocation(monkeypatch):
    with member(monkeypatch, "ada", "westhaven") as ada:
        answer = investigate(
            ada,
            "Check Coastline Foods missing east gate manifests against the scanner report",
        )
        assert {"coast-scan", "reader"} <= {r["id"] for r in answer["sources"]}
        assert "credit-complaint" not in str(answer)
        assert "t610" not in str(answer)
        assert "Several issues" not in str(answer)
        assert ada.post("/api/sources/ledger", json={"included": False}).is_success
        try:
            limited = investigate(ada, "Compare Lantern revenue in March and April")
            assert not limited["analysis"]["totals"] and "96000" not in str(limited)
        finally:
            ada.post("/api/sources/ledger", json={"included": True}).raise_for_status()
    with member(monkeypatch, "ben", "westhaven") as ben:
        assert ben.get("/api/evidence/confidential").status_code == 404
        for mode in ("keyword", "vector", "hybrid", "graph", "structured"):
            result = ben.post(
                "/api/search",
                json={"question": "BRASS-73 private contingency", "strategy": mode},
            )
            assert result.is_success and "BRASS-73" not in result.text


def test_speculative_release_plan_cannot_override_lookup_or_decision(monkeypatch):
    from synapse.models import Ollama

    monkeypatch.setattr(
        Ollama,
        "plan",
        lambda *_: ({"dependencies": True, "decisions": False}, {"name": "test"}),
    )
    with member(monkeypatch, "ben", "westhaven") as ben:
        for question, expected in [
            ("Is there an assignee for ticket 831?", {"t831"}),
            ("Which Keel policy did we agree on before April 15?", {"keel-log"}),
            ("Who owns ticket 612?", set()),
            ("Where is the east gate scanner report?", {"reader", "t611"}),
        ]:
            data = ben.post(
                "/api/investigate", json={"question": question, "plan_with_model": True}
            ).json()
            assert {r["id"] for r in data["sources"]} == expected
            assert not data["recommendation"] and not data["can_draft"]
