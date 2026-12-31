"""Simulate provider HTTP responses without making any requests to the Internet."""

import base64
import json
from copy import deepcopy

import pytest
from sqlalchemy import text
from synapse.connectors import online, pinned
from synapse.db import Viewer, authorized, database, ingest_database
from synapse.intake import refresh
from synapse.sync import ImportFailure

TIME = "2026-04-21T12:00:00Z"
UID = "10000000-0000-4000-8000-000000000001"
BODY = "Project: Atlas\nReview the export.\nSynthetic test fixture."
TITLE = "[Synapse fixture] Pilot"
KEYS = {
    "calendar": "abcd0123",
    "notion": UID,
    "jira": UID + "_12345",
    "gmail": "ab123456",
}


def fixtures():
    return {
        "calendar": {
            "id": KEYS["calendar"],
            "status": "confirmed",
            "visibility": "private",
            "organizer": {"self": True},
            "updated": TIME,
            "start": {"dateTime": TIME},
            "summary": TITLE,
            "description": BODY,
        },
        "gmail": {
            "id": KEYS["gmail"],
            "labelIds": ["DRAFT"],
            "internalDate": "1770000000000",
            "payload": {
                "mimeType": "text/plain",
                "headers": [{"name": "Subject", "value": TITLE}],
                "body": {"data": base64.urlsafe_b64encode(BODY.encode()).decode()},
            },
        },
        "jira": {
            "id": "12345",
            "key": "SYN-2",
            "fields": {
                "updated": TIME,
                "status": {"name": "Open"},
                "summary": TITLE,
                "description": {
                    "type": "doc",
                    "content": [
                        {
                            "type": "paragraph",
                            "content": [{"type": "text", "text": BODY}],
                        }
                    ],
                },
            },
        },
        "notion": {
            "id": UID,
            "object": "page",
            "last_edited_time": TIME,
            "properties": {"Name": {"title": [{"plain_text": TITLE}]}},
        },
    }


def blocks(i):
    return {
        "has_more": i == 1,
        "next_cursor": "next" if i == 1 else None,
        "results": [
            {
                "id": str(i),
                "parent": {"page_id": UID},
                "type": "paragraph",
                "has_children": False,
                "paragraph": {
                    "rich_text": [{"plain_text": "Notes" if i == 1 else BODY}]
                },
            }
        ],
    }


@pytest.mark.parametrize("provider", KEYS)
def test_read_and_withhold_on_identity_mismatch(cluster, monkeypatch, provider):
    record = fixtures()[provider]
    expected = {
        "gmail": "gmail.googleapis.com",
        "calendar": "www.googleapis.com",
        "jira": "api.atlassian.com",
        "notion": "api.notion.com",
    }
    paths = []

    class Client:
        def __init__(self, host, timeout):
            assert host == expected[provider] and timeout <= 15

        def request(self, method, path, headers):
            assert (
                method == "GET"
                and path.startswith("/")
                and "test-credential" not in path
            )
            assert headers["Authorization"] == "Bearer test-credential"
            if provider == "notion":
                assert headers["Notion-Version"] == "2026-12-01"
            paths.append(path)

        def getresponse(self):
            return self

        status = 200

        def close(self):
            pass

        def read(self, n):
            assert n <= 1048577
            if "/children" in paths[-1]:
                return json.dumps(
                    blocks(2 if "start_cursor=next" in paths[-1] else 1)
                ).encode()
            return json.dumps(record).encode()

    monkeypatch.setattr(online, "HTTPSConnection", Client)
    engine = ingest_database()

    def run():
        return refresh(
            engine,
            provider,
            KEYS[provider],
            lambda: pinned.READERS[provider](KEYS[provider], "test-credential"),
        )

    def visible():
        with authorized(database(), Viewer("intake", "reviewer")) as conn:
            return conn.execute(
                text("""SELECT v.body,v.author FROM resource_versions v JOIN resources r
                ON (r.id,r.org)=(v.resource_id,v.org) WHERE r.provider=:provider"""),
                {"provider": provider},
            ).all()

    assert run() == {"records": 1, "changes": 1}
    assert run()["changes"] == 0
    assert len(visible()) == 1 and BODY in visible()[0].body
    assert visible()[0].author == "Fixture author"
    record["id"] = "different"
    with pytest.raises(ImportFailure):
        run()
    assert not visible()


@pytest.mark.parametrize(
    "provider,mutation",
    [
        ("calendar", {"attendees": [{"email": "private@example.invalid"}]}),
        ("calendar", {"visibility": "default"}),
        ("gmail", {"labelIds": ["INBOX"]}),
        ("jira", {"key": "ORG-2"}),
        ("gmail", {"payload": {"mimeType": "multipart/mixed"}}),
        ("calendar", {"description": "Private record"}),
        ("calendar", {"summary": "Unmarked"}),
    ],
)
def test_reject_nonfixture(monkeypatch, provider, mutation):
    monkeypatch.setattr(pinned, "request", lambda *_: fixtures()[provider] | mutation)
    with pytest.raises(ValueError):
        pinned.READERS[provider](KEYS[provider], "test-credential")


def test_notion_changed_while_paginating(monkeypatch):
    original = fixtures()["notion"]
    responses = [
        original,
        blocks(1),
        blocks(2),
        deepcopy(original) | {"last_edited_time": "2026-04-22T00:00:00Z"},
    ]
    monkeypatch.setattr(pinned, "request", lambda *_: responses.pop(0))
    with pytest.raises(ValueError, match="page changed"):
        pinned.notion(UID, "fixture")


def test_notion_transient_request_ids(monkeypatch):
    original = fixtures()["notion"]
    responses = [
        original | {"request_id": "one"},
        blocks(1),
        blocks(2),
        original | {"request_id": "two"},
    ]
    monkeypatch.setattr(pinned, "request", lambda *_: responses.pop(0))
    assert BODY in pinned.notion(UID, "fixture")[0].content.body


def test_transport_retries_without_forwarding_secrets(monkeypatch):
    statuses = [503, 429, 200, 302]
    sleeps = []

    class Connection:
        def __init__(self, host, timeout):
            assert host == "slack.com"

        def request(self, method, path, headers):
            assert method == "GET"

        def getresponse(self):
            self.status = statuses.pop(0)
            return self

        def getheader(self, key, default):
            return "3" if self.status == 429 else default

        def read(self, limit):
            return b'{"ok":true}'

        def close(self):
            pass

    monkeypatch.setattr(online, "HTTPSConnection", Connection)
    monkeypatch.setattr(online.time, "sleep", sleeps.append)
    assert online.request("slack", "/api/conversations.history", "test-credential") == {
        "ok": True
    }
    assert sleeps == [1, 3]
    with pytest.raises(OSError, match="refused"):
        online.request("slack", "/api/conversations.history", "test-credential")
