from datetime import UTC, datetime, timedelta

import pytest
from synapse.knowledge import canonical, extract
from synapse.review_matches import review_matches

WHEN = datetime(2026, 8, 5, tzinfo=UTC)


def record(key, provider, body, title="", days=0):
    when = WHEN + timedelta(days=days)
    return {
        "id": key,
        "title": title,
        "body": body,
        "provider": provider,
        "occurred_at": when,
        "assertions": extract(provider, "repo/" + key, body, "Reviewer", when),
    }


@pytest.mark.parametrize("provider", ["gmail", "slack", "github"])
def test_explicit_reference_spans(provider):
    body = "Refs: issue 84, TICKET 26 and issue no. 777. Check #18. Ignore order 124, code_#909, issue 2026-05-01 and ticket 42B."
    refs = [
        f
        for f in record("99", provider, body)["assertions"]
        if f["predicate"] == "references"
    ]
    assert [canonical("references", f["object"]) for f in refs] == [
        "#84",
        "#26",
        "#777",
        "#18",
    ]
    assert all(
        body[f["start"] : f["end"]] == f["object"] and f["kind"] == "inferred"
        for f in refs
    )


@pytest.fixture
def incident():
    return [
        record(
            "email",
            "gmail",
            "Customer: Meteor\nOur card reader skips printed receipts on every third order.",
        ),
        record(
            "97", "github", "A patch for printed receipts", "Card reader precision", 1
        ),
        record("message", "slack", "Check ticket 97 for a card reader patch.", days=2),
    ]


def test_suggestions_are_ephemeral(incident):
    reviewed = review_matches("Who owns Meteor's failure?", incident, incident)
    assert [r["id"] for r in reviewed] == ["97", "message"]
    assert all("review" not in r for r in incident)
    for r in reviewed:
        check = r["review"]
        assert check["verification_required"]
        assert check["report"] == "email" and check["corroboration"] == "message"
        assert (
            check["title_phrase"] == "card reader"
            and check["body_phrase"] == "printed receipts"
        )


@pytest.mark.parametrize(
    "conflict",
    [
        "hidden_ticket",
        "hidden_message",
        "duplicate_number",
        "competing_link",
        "ambiguous_ticket",
        "old_ticket",
        "other_customer",
        "explicit_link",
        "different_project",
        "same_source",
        "explicit_question",
    ],
)
def test_unverified_relationship_abstains(incident, conflict):
    q = "What happened to Meteor?"
    if conflict == "hidden_ticket":
        incident.pop(1)
    elif conflict == "hidden_message":
        incident.pop()
    elif conflict == "duplicate_number":
        incident.append(dict(incident[1], id="other-repo", title="unrelated issue"))
    elif conflict == "competing_link":
        incident.append(record("update", "gmail", "Card reader patch is on issue 28."))
    elif conflict == "ambiguous_ticket":
        incident.append(record("43", "github", "printed receipts", "Card reader"))
    elif conflict == "old_ticket":
        incident[1]["occurred_at"] = WHEN - timedelta(days=8)
    elif conflict == "other_customer":
        incident[1] = record(
            "97", "github", "Customer: North\nprinted receipts", "Card reader"
        )
    elif conflict == "explicit_link":
        incident[0] = record("email", "gmail", incident[0]["body"] + " See ticket 12.")
    elif conflict == "different_project":
        incident[0] = record("email", "gmail", "Project: Blue\n" + incident[0]["body"])
        incident[1] = record(
            "97", "github", "Project: Red\nprinted receipts", "Card reader"
        )
    elif conflict == "same_source":
        incident[-1]["id"] = "email"
    elif conflict == "explicit_question":
        q = "Meteor issue 425"
    assert not review_matches(q, incident, incident)


def test_review_is_opt_in_and_uses_current_grants(cluster, monkeypatch, incident):
    from conftest import member_app
    from fastapi.testclient import TestClient
    from synapse.connectors.types import Change, Content
    from synapse.db import database
    from synapse.ingestion import apply_change

    org = "westhaven"
    with database(admin=True).begin() as conn:
        for r in incident:
            change = Change(
                operation="create",
                key="trial-" + r["id"],
                case_name="Review",
                event_id="trial-" + r["id"],
                external_id="repo/" + r["id"],
                location="support",
                changed_at=r["occurred_at"],
                readers=("ada",) if r["provider"] == "github" else ("ada", "ivy"),
                content=Content(
                    author="Reviewer", title=r["title"] or "Support", body=r["body"]
                ),
            )
            apply_change(conn, org, r["provider"], change)
    monkeypatch.setenv("DEMO_ORG", org)
    q = {"question": "Who owns Meteor's card reader failure?"}
    for name in ("ada", "ivy"):
        monkeypatch.setenv("DEMO_USER", name)
        with TestClient(member_app()) as api:
            # User questions and source text should normalize references identically.
            for prompt in ("ticket no. 97", "#97"):
                direct = api.post("/api/search", json={"question": prompt})
                direct.raise_for_status()
                if name == "ada":
                    assert direct.json()[0]["id"] == "trial-97"
                else:
                    assert "trial-97" not in direct.text
            response = api.post("/api/search", json={**q, "strategy": "review"})
            response.raise_for_status()
            flagged = [s for s in response.json() if s.get("review")]
            if name == "ada":
                assert {s["id"] for s in flagged} == {"trial-97", "trial-message"}
                assert all(s["review"]["verification_required"] for s in flagged)
            else:
                assert not flagged and "trial-97" not in response.text
            for path in ("/api/search", "/api/investigate"):
                ordinary = api.post(path, json=q)
                ordinary.raise_for_status()
                assert "verification_required" not in ordinary.text
                if name == "ivy":
                    assert "trial-97" not in ordinary.text
