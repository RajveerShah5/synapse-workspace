import pytest
from conftest import member_app
from fastapi.testclient import TestClient
from sqlalchemy import text
from synapse.db import database, workflow_database
from synapse.monitoring import heartbeat

pytestmark = pytest.mark.usefixtures("cluster")


def member(monkeypatch, name="riley"):
    monkeypatch.setenv("DEMO_ORG", "solstice")
    monkeypatch.setenv("DEMO_USER", name)
    return TestClient(member_app())


def ask(api, question, **options):
    response = api.post("/api/investigate", json={"question": question, **options})
    assert response.status_code == 200
    result = response.json()
    sources = {s["id"]: s for s in result["sources"]}
    for f in result["findings"]:
        s = sources[f["source"]]
        assert f["text"] in f["quote"] == s[f["field"]][f["start"] : f["end"]]
    return result


def test_plan_and_dependency_boundaries(monkeypatch):
    with member(monkeypatch) as api:
        result = ask(api, "What blocks #451 and what was decided?")
        assert {s["id"] for s in result["sources"]} == {
            "platform-451",
            "platform-452",
            "platform-453",
            "aurora-decisions",
        }
        assert "Mira Patel" in str(result["findings"])
        assert len(result["trace"]["steps"]) >= 4
        assert not result["can_draft"]
        named = ask(api, "What is blocking Aurora?")
        assert len(named["sources"]) == 3
        assert "Resolved one starting issue" in named["trace"]["steps"][0]
        both = ask(api, "Compare owner and status of #451 and #452")
        assert len(both["sources"]) == 2
        assert not both["can_draft"]
    with member(monkeypatch, "sam") as api:
        result = ask(api, "What blocks #451?")
        assert "Mira Patel" not in str(result)
        assert "platform-453" not in str(result)
        assert "Cannot verify #453" in str(result["uncertainty"])
        assert "Mira Patel" not in api.get("/api/overview").text
        assert not api.get("/api/catalog", params={"q": "regional recovery"}).json()


def test_release_question_without_model(monkeypatch):
    question = "Can we ship Aurora? What's holding us up?"
    with member(monkeypatch) as api:
        result = ask(api, question)
        assert "verified restore" in str(result["findings"])
        assert "#453" in result["recommendation"]
        assert not result["can_draft"]
        assert not ask(api, "Can we ship UnrelatedProject?")["sources"]
    with member(monkeypatch, "sam") as api:
        result = ask(api, question)
        assert "Cannot verify #453" in str(result["uncertainty"])
        assert result["recommendation"] is None and "Mira Patel" not in str(result)


def test_historical_decisions_and_followup(monkeypatch):
    with member(monkeypatch) as api:
        topic = {"id": "platform-451", "revision": 1}
        for date, team in [
            ("2026-03-01", "Research"),
            ("2026-03-10", "Platform"),
            ("2026-04-02", "Delivery"),
        ]:
            result = ask(api, "Who owned it on " + date + "?", context=topic)
            assert [
                f["text"]
                for f in result["findings"]
                if f["label"].startswith("Team on")
            ] == [team]
        old = ask(api, "What was decided for Aurora on March 20?")
        assert "all pilot accounts" in str(old["findings"]) and "one region" not in str(
            old["findings"]
        )
        current = ask(api, "What was decided for Aurora?")
        assert "one region" in str(current["findings"])
        assert (
            api.post(
                "/api/investigate",
                json={"question": "Who owns it?", "context": dict(topic, revision=2)},
            ).status_code
            == 409
        )


def toggle(api, control, code=200):
    fields = {k: control[k] for k in ("kind", "version", "fingerprint")}
    response = api.post(
        "/api/overview", json={**fields, "enabled": not control["enabled"]}
    )
    assert response.status_code == code
    return response.json()


def test_durable_personal_review_and_mutes(monkeypatch):
    with member(monkeypatch) as api:
        data = api.get("/api/overview").json()
        project = data["projects"][0]
        assert project["blocked"] == 2
        assert any(a["rule"] == "missing" for a in data["alerts"])
        approval = project["approval"]
        assert toggle(api, approval) == toggle(api, approval)
        toggle(api, project["records"][0]["read"])
        toggle(api, data["alerts"][0]["control"])
        updated = api.get("/api/overview").json()
        assert updated["projects"][0]["approval"]["enabled"]
        assert updated["projects"][0]["records"][0]["read"]["enabled"]
        assert updated["alerts"][0]["control"]["enabled"]
        toggle(api, updated["settings"]["blocked"]["control"])
        assert all(
            a["rule"] != "blocked" for a in api.get("/api/overview").json()["alerts"]
        )
        with member(monkeypatch, "sam") as other:
            private = other.get("/api/overview").json()
            assert not private["projects"][0]["approval"]["enabled"]
            assert any(a["rule"] == "blocked" for a in private["alerts"])
            toggle(other, approval, 409)
        assert api.post("/api/sources/github", json={"included": False}).is_success
        try:
            scoped = api.get("/api/overview")
            assert "platform-451" not in scoped.text
            assert not scoped.json()["projects"][0]["approval"]["enabled"]
            toggle(api, approval, 409)
        finally:
            api.post("/api/sources/github", json={"included": True})


def test_worker_liveness_and_request_limit(monkeypatch):
    with member(monkeypatch) as api:
        assert not api.get("/api/operations").json()["worker"]["online"]
        heartbeat(workflow_database(True))
        response = api.get("/api/operations")
        assert response.json()["worker"]["online"]
        assert len(response.headers["x-request-id"]) == 32
        assert (
            api.post("/api/investigate", json={"question": "A" * 66000}).status_code
            == 413
        )
        with database(admin=True).begin() as conn:
            conn.execute(
                text(
                    "UPDATE worker_heartbeat SET last_seen=now()-interval '40 seconds'"
                )
            )
        assert not api.get("/api/operations").json()["worker"]["online"]


def test_cycle_and_budget(monkeypatch):
    with member(monkeypatch) as api:
        result = ask(api, "Check status for #451 #452 #453 #454 #455 #456 #457")
        assert "six-issue limit" in str(result["uncertainty"])
        with database(admin=True).begin() as conn:
            conn.execute(
                text("""UPDATE resource_versions SET
                body=body||E'\\nDepends on: #451',
                assertions=assertions||jsonb_build_array(jsonb_build_object(
                'subject','github/platform/453','predicate','depends on','object','#451',
                'kind','inferred','start',length(body)+1,'end',length(body)+17))
                WHERE org='solstice' AND resource_id='platform-453'""")
            )
        try:
            assert "circular" in str(ask(api, "What blocks #451?")["uncertainty"])
        finally:
            with database(admin=True).begin() as conn:
                conn.execute(
                    text("""UPDATE resource_versions SET body=left(body,-17),assertions=assertions - -1
                          WHERE org='solstice' AND resource_id='platform-453'""")
                )


def test_planner_scoped_to_question_and_current_reader(monkeypatch):
    from synapse.models import Ollama

    calls = []

    def plan(self, question):
        calls.append(question)
        return {"dependencies": True, "decisions": True}, {
            "name": "stub",
            "input_tokens": 5,
            "output_tokens": 3,
        }

    monkeypatch.setattr(Ollama, "plan", plan)
    question = "Is Aurora ready to ship? What rollout policy did we choose?"
    with member(monkeypatch) as api:
        result = ask(api, question, plan_with_model=True)
        assert result["trace"]["planning"]["mode"] == "local"
        assert "one region" in str(result["findings"])
        assert "#453" in result["recommendation"]
        assert not result["can_draft"]
        direct = ask(api, "Who owns #451?", plan_with_model=True)
        assert (
            len(direct["sources"]) == 1
            and direct["trace"]["planning"]["mode"] == "direct"
        )
        ask(api, "What blocks Aurora?")
        assert calls == [question]
    with member(monkeypatch, "sam") as api:
        limited = ask(api, question, plan_with_model=True)
        assert calls == [question, question]
        assert limited["recommendation"] is None and "Mira Patel" not in str(limited)
        assert not limited["can_draft"]


@pytest.mark.parametrize(
    "bad",
    [
        {"dependencies": True, "decisions": True, "post_to": "#451"},
        {"dependencies": "true", "decisions": False},
        None,
    ],
)
def test_planning_invalid_or_unavailable_falls_back(monkeypatch, bad):
    from synapse.models import Ollama

    def plan(*_):
        if bad is None:
            raise TimeoutError("hidden provider message")
        return bad, {}

    monkeypatch.setattr(Ollama, "plan", plan)
    with member(monkeypatch) as api:
        result = ask(api, "What blocks #451?", plan_with_model=True)
        assert result["trace"]["planning"]["mode"] == "fallback"
        assert "hidden provider message" not in str(result)
        assert len(result["sources"]) == 3
        assert not result["can_draft"] and not api.get("/api/workflows").json()


def test_dependency_recommendations():
    from synapse.planning import next_check

    edges = {"#1": ["#2"], "#2": ["#3"]}
    assert not next_check({"#2": "open"}, edges)
    assert "#2" in next_check({"#2": "open", "#3": "closed"}, edges)
    assert "#3" in next_check({"#2": "open", "#3": "blocked"}, edges)
    assert "All listed dependencies are closed" in next_check(
        {"#2": "closed", "#3": "closed"}, edges
    )
