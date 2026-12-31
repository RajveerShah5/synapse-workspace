"""Exercise the Responses API contract with a fake transport. Never use a real API key."""

import json

import pytest
from conftest import member_app
from fastapi.testclient import TestClient
from synapse.models import GPT

QUESTION = "What happened with the Acme sync again?"
PLAN = {"dependencies": False, "decisions": False}


def response(parsed):
    return {
        "status": "completed",
        "output": [
            {"type": "reasoning"},
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": json.dumps(parsed)}],
            },
        ],
        "usage": {"input_tokens": 55, "output_tokens": 12},
    }


@pytest.fixture
def transport(monkeypatch):
    calls = []
    replies = []
    monkeypatch.setenv("SYNAPSE_OPENAI_VIEWER", "northstar:maya")
    monkeypatch.setenv("SYNAPSE_OPENAI_API_KEY", "test-only-placeholder")
    monkeypatch.setenv("SYNAPSE_OPENAI_MODEL", "gpt-5.4")

    class Connection:
        def __init__(self, host, timeout):
            assert host == "api.openai.com" and timeout <= 20

        def request(self, method, path, body, headers):
            assert (method, path) == ("POST", "/v1/responses")
            assert headers["Authorization"] == "Bearer test-only-placeholder"
            request = json.loads(body)
            assert request["store"] is False and "tools" not in request
            assert request["text"]["format"]["strict"] is True
            assert request["text"]["format"]["schema"]["additionalProperties"] is False
            assert request["model"] == "gpt-5.4"
            calls.append(json.loads(request["input"]))

        def getresponse(self):
            assert replies, "Unexpected call"
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            self.status = reply if isinstance(reply, int) else 200
            self.data = json.dumps(reply).encode()
            return self

        def read(self, size):
            return self.data[:size]

        def close(self):
            pass

    monkeypatch.setattr("synapse.models.HTTPSConnection", Connection)
    return calls, replies


@pytest.fixture
def api(cluster, transport, monkeypatch):
    monkeypatch.setenv("DEMO_ORG", "northstar")
    monkeypatch.setenv("DEMO_USER", "maya")
    with TestClient(member_app()) as client:
        yield client


def ask(api, question=QUESTION, **opts):
    return api.post("/api/investigate", json={"question": question, **opts})


def test_opt_in_requires_both_configuration_and_viewer(api, transport, monkeypatch):
    calls, _ = transport
    assert api.get("/api/ai").json() == {"openai": True}
    assert ask(api).is_success
    assert ask(api, gpt="plan", plan_with_model=True).status_code == 422
    assert ask(api, gpt="plan", local_model=True).status_code == 422
    assert ask(api, gpt="bad").status_code == 422
    for q in ["Who owns #1842?", "What is the revenue of Unknown?"]:
        assert (
            ask(api, q, gpt="plan_and_select").json()["trace"]["openai_attempts"] == 0
        )
    monkeypatch.setenv("SYNAPSE_OPENAI_VIEWER", "meridian:maya")
    assert api.get("/api/ai").json() == {"openai": False}
    assert ask(api, gpt="plan").status_code == 403
    monkeypatch.setenv("SYNAPSE_OPENAI_VIEWER", "northstar:maya")
    monkeypatch.delenv("SYNAPSE_OPENAI_API_KEY")
    assert ask(api, gpt="plan_and_select").status_code == 403
    assert calls == []


def test_question_only_and_separate_passages(api, transport):
    calls, replies = transport
    replies.extend(
        [response(PLAN), response(PLAN), response({"passages": [0, 0, 999]})]
    )
    first = ask(api, gpt="plan").json()
    assert calls == [{"question": QUESTION}]
    assert first["trace"]["planning"]["mode"] == "openai"
    assert first["trace"]["external_cost_usd"] is None
    assert first["trace"]["openai_attempts"] == 1
    assert first["trace"]["planning"]["input_tokens"] == 55
    result = ask(api, gpt="plan_and_select")
    assert result.is_success and "test-only-placeholder" not in result.text
    assert len(calls) == 3 and calls[1] == calls[0]
    assert set(calls[2]) == {"question", "passages"}
    assert all(
        s not in json.dumps(calls)
        for s in ["ORCHID", "CYPRESS", "test-only-placeholder"]
    )
    data = result.json()
    assert data["trace"]["openai_attempts"] == 2
    assert [
        x["quote"] for x in data["findings"] if x["label"] == "Selected passage"
    ] == [calls[2]["passages"]["0"]]
    assert not api.get("/api/workflows").json()


@pytest.mark.parametrize(
    "bad",
    [
        TimeoutError("private"),
        429,
        401,
        500,
        {"status": "incomplete"},
        response({**PLAN, "action": "write"}),
        response({"dependencies": "yes", "decisions": True}),
        {"status": "completed", "output": []},
    ],
)
def test_planning_failure_is_local_and_does_not_retry(api, transport, bad):
    calls, replies = transport
    replies.append(bad)
    answer = ask(api, gpt="plan_and_select")
    assert answer.is_success and "private" not in answer.text
    assert answer.json()["trace"]["planning"]["mode"] == "fallback"
    assert answer.json()["findings"] and len(calls) == 1


def test_bounded_selection_and_invalid_response(api, transport):
    calls, replies = transport
    replies.extend(
        [
            response({"passages": [0, 11, 12, -1]}),
            response(PLAN),
            response({"passages": [True]}),
        ]
    )
    assert GPT().choose("Sample", ["x" * 650] * 20)[0] == [0, 11]
    assert len(calls[0]["passages"]) == 12 and len(calls[0]["passages"]["0"]) == 600
    result = ask(api, gpt="plan_and_select").json()
    assert result["trace"]["model"]["error"] == "openai_selection_failed"
    assert result["findings"] and len(calls) == 3
