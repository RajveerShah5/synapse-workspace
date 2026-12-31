import json
import subprocess

import pytest
from synapse.connectors.github_cli import DESCRIPTION, MARKER, FixtureCLI, read_page

REPO = "fake/synapse-fixture-lab"


def test_cli_transport_is_pinned_and_read_only(monkeypatch):
    calls = []

    def run(args, **kwargs):
        assert args[:7] == [
            "gh",
            "api",
            "--hostname",
            "github.com",
            "--method",
            "GET",
            "--include",
        ]
        assert (
            not {"GH_TOKEN", "GITHUB_TOKEN", "INGEST_PASSWORD"} & kwargs["env"].keys()
        )
        assert kwargs["stderr"] == subprocess.DEVNULL
        path = args[-1]
        calls.append(path)
        link = ""
        if path == "repositories/88":
            data = {
                "id": 88,
                "description": DESCRIPTION,
                "owner": {"type": "User"},
                "full_name": REPO,
                "private": True,
                "has_issues": True,
            }
        else:
            assert path.startswith("repositories/88/issues?")
            if path.endswith("page=1"):
                link = 'Link: <https://untrusted.invalid/next>; rel="next"\r\n'
                data = [
                    {
                        "id": 321,
                        "repository_url": "https://api.github.com/repos/" + REPO,
                        "number": 1,
                        "created_at": "2026-03-19T12:00:00Z",
                        "updated_at": "2026-03-19T12:00:00Z",
                        "user": {"login": "excluded"},
                        "title": "Synthetic",
                        "body": MARKER,
                        "state": "open",
                        "assignees": [],
                    }
                ]
            else:
                assert path.endswith("page=2")
                data = []
        kwargs["stdout"].write(
            ("HTTP/2.0 200 OK\r\n" + link + "\r\n" + json.dumps(data)).encode()
        )

    monkeypatch.setattr(subprocess, "run", run)
    item = FixtureCLI(REPO, 88).inventory()[1]
    assert item.content().author == "Fixture author"
    assert len(calls) == 4 and calls[0] == calls[-1] == "repositories/88"
    with pytest.raises(ValueError):
        read_page(88, "/users")
    with pytest.raises(ValueError):
        FixtureCLI("fake/unrelated", 88)


@pytest.mark.parametrize(
    "mutation", ["private", "description", "id", "unmarked", "assigned", "pull_request"]
)
def test_fixture_only(monkeypatch, mutation):
    def read(_id, suffix):
        if suffix:
            row = {"body": MARKER, "assignees": []}
            if mutation == "unmarked":
                row["body"] = "Other"
            if mutation == "assigned":
                row["assignees"] = [{}]
            if mutation == "pull_request":
                row["pull_request"] = {}
            return [row], ""
        meta = {
            "id": 88,
            "description": DESCRIPTION,
            "private": True,
            "owner": {"type": "User"},
            "full_name": REPO,
            "has_issues": True,
        }
        if mutation in meta:
            meta[mutation] = False
        return meta, ""

    monkeypatch.setattr("synapse.connectors.github_cli.read_page", read)
    with pytest.raises(ValueError):
        FixtureCLI(REPO, 88).inventory()


def test_public_fixture_uses_only_verified_owner_issues(monkeypatch):
    from synapse.connectors.github import Repository

    meta = {
        "id": 88,
        "description": DESCRIPTION,
        "private": False,
        "visibility": "public",
        "owner": {"type": "User", "login": "fake", "id": 15},
        "full_name": REPO,
        "has_issues": True,
    }
    issue = {
        "id": 321,
        "repository_url": "https://api.github.com/repos/" + REPO,
        "number": 1,
        "created_at": "2026-03-19T12:00:00Z",
        "updated_at": "2026-03-19T12:00:00Z",
        "user": {"login": "fake", "id": 15},
        "author_association": "OWNER",
        "title": "Synthetic",
        "body": MARKER,
        "state": "open",
        "assignees": [],
    }

    def read(_id, suffix):
        if not suffix:
            return meta, ""
        return [
            {**issue, "user": {"login": "fake", "id": 16}},
            {**issue, "author_association": "NONE"},
            {**issue, "pull_request": {}},
            {**issue, "user": None},
            {**issue},
        ], ""

    monkeypatch.setattr("synapse.connectors.github_cli.read_page", read)
    found = FixtureCLI(REPO, 88).inventory()
    assert list(found) == [1] and found[1].content().author == "Fixture author"
    with pytest.raises(ValueError):
        Repository(REPO, 88)._check_visibility(meta)
    issue["body"] = "missing marker"
    with pytest.raises(ValueError):
        FixtureCLI(REPO, 88).inventory()
    meta["owner"]["login"] = "other"
    with pytest.raises(ValueError):
        FixtureCLI(REPO, 88)._check_visibility(meta)
