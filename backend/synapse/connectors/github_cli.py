"""Opt-in native lab transport. gh retains the operator credential."""

import json
import os
import re
import subprocess
from tempfile import TemporaryFile

from synapse.connectors.github import MAX_BYTES, Repository

DESCRIPTION = "Synapse synthetic connector test. Fictional issues only."
MARKER = "Synthetic test fixture."


def read_page(repo_id: int, suffix: str):
    # Pin a numeric endpoint even if someone renames or replaces the repository.
    if (
        type(repo_id) is not int
        or repo_id <= 0
        or (
            suffix
            and not re.fullmatch(
                r"/issues\?state=all&sort=created&direction=asc&per_page=100&page=[1-9][0-9]?",
                suffix,
            )
        )
    ):
        raise ValueError("Invalid fixture request")
    with TemporaryFile() as out:
        try:
            subprocess.run(
                [
                    "gh",
                    "api",
                    "--hostname",
                    "github.com",
                    "--method",
                    "GET",
                    "--include",
                    "-H",
                    "X-GitHub-Api-Version: 2026-03-10",
                    f"repositories/{repo_id}{suffix}",
                ],
                env={
                    "HOME": os.environ["HOME"],
                    "PATH": os.environ["PATH"],
                    "GH_PROMPT_DISABLED": "1",
                    "GH_NO_UPDATE_NOTIFIER": "1",
                },
                stdin=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdout=out,
                check=True,
                timeout=20,
            )
        except (OSError, subprocess.SubprocessError):
            raise OSError("GitHub CLI read failed") from None
        out.seek(0)
        status = out.readline(256).split()
        if len(status) < 2 or status[1] != b"200":
            raise OSError("Unexpected response status")
        link = ""
        for _ in range(128):
            line = out.readline(8192)
            if line in (b"\n", b"\r\n"):
                break
            if not line.endswith(b"\n"):
                raise ValueError("Invalid fixture response")
            name, _, value = line.partition(b":")
            if name.lower() == b"link":
                link = value.decode("ascii").strip()
        else:
            raise ValueError("Excess headers")
        data = out.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("Page too large")
        return json.loads(data), link


class FixtureCLI(Repository):
    def __init__(self, repo: str, repo_id: int):
        super().__init__(repo, repo_id)
        self._public_owner = None
        if not self.repo.endswith("/synapse-fixture-lab"):
            raise ValueError("Use the dedicated synapse-fixture-lab repository")

    def _check_visibility(self, meta):
        if meta["private"] is True:
            self._public_owner = None
            return
        owner = meta["owner"]
        if (
            meta["private"] is not False
            or meta.get("visibility") != "public"
            or type(owner.get("id")) is not int
            or owner["id"] <= 0
            or owner.get("login", "").lower() != self.repo.split("/")[0]
        ):
            raise ValueError("Unexpected public fixture owner")
        self._public_owner = owner["id"]

    def _get(self, suffix):
        data, link = read_page(self.repo_id, suffix)
        if not suffix:
            if (
                data.get("description") != DESCRIPTION
                or data["owner"]["type"] != "User"
            ):
                raise ValueError("Unexpected lab repository")
        else:
            if not isinstance(data, list):
                raise ValueError("Invalid fixture page")
            if self._public_owner is not None:
                # Never ingest public submissions, even if they copy the marker.
                data = [
                    row
                    for row in data
                    if "pull_request" not in row
                    and row.get("author_association") == "OWNER"
                    and (row.get("user") or {}).get("id") == self._public_owner
                ]
            for row in data:
                if (
                    "pull_request" in row
                    or row.get("assignees") != []
                    or not (row.get("body") or "").rstrip().endswith(MARKER)
                ):
                    raise ValueError("Expected only unassigned synthetic fixtures")
                row["user"] = {"login": "Fixture author"}
        return data, link
