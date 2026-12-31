"""Small, append-only JSONL recordings, with synthetic identity and ACL fields."""

import json
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import ClassVar

from synapse.connectors.types import Change, Content, Cursor, Page

SOURCES = Path(__file__).resolve().parents[3] / "datasets/sources"


@dataclass
class Recording:
    org: str
    history: Path
    updates: Path | None = None
    provider: ClassVar[str]

    def normalize(self, raw: dict) -> Change:
        raise NotImplementedError

    def page(self, cursor: Cursor, limit: int) -> Page:
        # Re-read this tiny recording to detect edits before the committed offset.
        # A live connector would persist its upstream continuation token instead.
        lines = self.history.read_bytes().splitlines()
        if self.updates:
            lines.extend(self.updates.read_bytes().splitlines())
        start = cursor.position
        digest = sha256()
        for line in lines[:start]:
            digest.update(line + b"\n")
        if start > len(lines) or (start and cursor.prefix_hash != digest.hexdigest()):
            raise ValueError("Source history changed before checkpoint")
        changes = []
        for line in lines[start : start + limit]:
            changes.append(self.normalize(json.loads(line)))
            digest.update(line + b"\n")
        end = start + len(changes)
        return Page(tuple(changes), Cursor(end, digest.hexdigest()), end < len(lines))


class Slack(Recording):
    provider = "slack"

    def normalize(self, raw: dict) -> Change:
        if raw["team_id"] != self.org:
            raise ValueError("Mismatched Slack team")
        event = raw["event"]
        op = {
            "message": "create",
            "message_changed": "edit",
            "message_deleted": "delete",
            "access_changed": "access",
        }[event["type"]]
        return Change(
            event_id=raw["event_id"],
            changed_at=raw["event_time"],
            external_id=event["channel"] + "/" + event["ts"],
            operation=op,
            location="#" + event["channel_name"] if op == "create" else None,
            key=raw.get("key"),
            case_name=raw.get("case"),
            readers=raw.get("readers"),
            content=Content(
                author=event["user"], title=event["subject"], body=event["text"]
            )
            if op in ("create", "edit")
            else None,
        )


class GitHub(Recording):
    provider = "github"

    def normalize(self, raw: dict) -> Change:
        full_name = raw["repository"]["full_name"]
        owner, repo = full_name.split("/")
        if owner != self.org:
            raise ValueError("Mismatched GitHub owner")
        issue = raw["issue"]
        if type(issue["number"]) is not int or issue["number"] <= 0:
            raise ValueError("Invalid issue number")
        op = {
            "opened": "create",
            "edited": "edit",
            "deleted": "delete",
            "access_changed": "access",
        }[raw["action"]]
        return Change(
            event_id=raw["delivery_id"],
            changed_at=raw["delivered_at"],
            external_id=f"{repo}/{issue['number']}",
            operation=op,
            location=full_name if op == "create" else None,
            key=raw.get("key"),
            case_name=raw.get("case"),
            readers=raw.get("readers"),
            content=Content(
                author=issue["user"]["name"], title=issue["title"], body=issue["body"]
            )
            if op in ("create", "edit")
            else None,
        )


@dataclass(kw_only=True)
class Snapshot(Recording):
    provider: str

    def normalize(self, raw):
        from synapse.connectors.workspace import normalize

        return normalize(self.org, self.provider, raw)


def recordings() -> list[Recording]:
    feeds = []
    for adapter in (Slack, GitHub):
        for history in sorted(SOURCES.glob(f"*.{adapter.provider}.jsonl")):
            org = history.name.split(".")[0]
            updates = history.with_suffix(".changes.jsonl")
            feeds.append(adapter(org, history, updates if updates.exists() else None))
    for provider in ("drive", "calendar", "gmail", "jira", "notion", "ledger"):
        for history in sorted(SOURCES.glob(f"*.{provider}.jsonl")):
            updates = history.with_suffix(".changes.jsonl")
            feed = Snapshot(
                history.name.split(".")[0],
                history,
                updates if updates.exists() else None,
                provider=provider,
            )
            feeds.append(feed)
    return feeds
