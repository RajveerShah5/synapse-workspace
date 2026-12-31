"""Read one explicitly pinned synthetic repository. Never follow provider URLs."""

import json
import re
import time
from collections.abc import Callable
from http.client import HTTPSConnection
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, PositiveInt, model_validator

from synapse.connectors.types import Content

MAX_BYTES = 8 * 1024 * 1024
MAX_PAGES = 10


class Actor(BaseModel):
    login: str = Field(min_length=1, max_length=100)


class Issue(BaseModel):
    id: PositiveInt
    number: PositiveInt
    title: str = Field(min_length=1, max_length=1000)
    body: str | None = Field(max_length=65536)
    state: Literal["open", "closed"]
    user: Actor | None
    assignees: list[Actor]
    created_at: AwareDatetime
    updated_at: AwareDatetime

    @model_validator(mode="after")
    def timestamps(self):
        if self.updated_at < self.created_at:
            raise ValueError("Invalid timestamps")
        return self

    def content(self):
        lines = ["Status: " + self.state]
        lines.extend("Assignee: " + a.login for a in self.assignees)
        if self.body:
            lines.extend(["", self.body])
        return Content(
            author=self.user.login if self.user else "Deleted user",
            title=self.title,
            body="\n".join(lines),
        )


class Repository:
    def __init__(self, repo: str, repo_id: int):
        if (
            not re.fullmatch(r"[a-zA-Z0-9-]{1,39}/[a-zA-Z0-9_.-]{1,100}", repo)
            or repo.split("/")[1] in {".", ".."}
            or repo_id <= 0
        ):
            raise ValueError("Invalid repository")
        self.repo = repo.lower()
        self.repo_id = repo_id

    def _get(self, suffix):
        raise NotImplementedError

    def _check_visibility(self, meta):
        if meta["private"] is not True:
            raise ValueError("Expected a private repository")

    def _check(self):
        meta, _ = self._get("")
        if (
            meta["id"] != self.repo_id
            or meta["full_name"].lower() != self.repo
            or meta["has_issues"] is not True
        ):
            raise ValueError("Unexpected repository")
        self._check_visibility(meta)

    def inventory(self):
        self._check()
        found = {}
        ids = set()
        for page in range(1, MAX_PAGES + 1):
            rows, link = self._get(
                f"/issues?state=all&sort=created&direction=asc&per_page=100&page={page}"
            )
            if not isinstance(rows, list) or len(rows) > 100:
                raise ValueError("Invalid page")
            for row in rows:
                if (
                    row["repository_url"].lower()
                    != "https://api.github.com/repos/" + self.repo
                ):
                    raise ValueError("Mismatched repository")
                if "pull_request" in row:
                    continue
                issue = Issue.model_validate(row)
                if issue.number in found or issue.id in ids:
                    raise ValueError("Unstable page boundary")
                found[issue.number] = issue
                ids.add(issue.id)
            # Reconstruct the next request on the fixed host, ignoring link targets.
            if 'rel="next"' not in link:
                self._check()
                return found
        raise ValueError("Sandbox inventory exceeds limit")


class GitHub(Repository):
    def __init__(self, repo: str, repo_id: int, token: str | Callable[[], str]):
        super().__init__(repo, repo_id)
        if not callable(token) and (
            not token or not re.fullmatch(r"[A-Za-z0-9_]+", token)
        ):
            raise ValueError("Missing or malformed GitHub credential")
        self._token = token

    def _connect(self):
        return HTTPSConnection("api.github.com", timeout=10)

    def _get(self, suffix):
        for attempt in range(3):
            client = self._connect()
            try:
                client.request(
                    "GET",
                    "/repos/" + self.repo + suffix,
                    headers={
                        "Authorization": "Bearer "
                        + (self._token() if callable(self._token) else self._token),
                        "Accept": "application/vnd.github+json",
                        "User-Agent": "Synapse-Synthetic-Lab",
                        "X-GitHub-Api-Version": "2026-03-10",
                    },
                )
                response = client.getresponse()
                if response.status in (502, 503, 504) and attempt < 2:
                    time.sleep(0.3 * 2**attempt)
                    continue
                if response.status != 200:
                    raise OSError("Repository read failed")
                data = response.read(MAX_BYTES + 1)
                if len(data) > MAX_BYTES:
                    raise ValueError("Page too large")
                return json.loads(data), response.getheader("Link", "")
            finally:
                client.close()
        raise OSError("Retry budget exhausted")
