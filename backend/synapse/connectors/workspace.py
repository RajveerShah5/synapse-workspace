"""Adapters for synthetic provider snapshots with an explicit trusted grant envelope."""

import base64
import re

from synapse.connectors.types import Change, Content


def flatten(value):
    if value.get("type") == "text":
        return value["text"]
    sep = "\n" if value.get("type") == "doc" else ""
    return sep.join(flatten(c) for c in value["content"])


def content(provider, item):
    if provider == "drive":
        if item["mimeType"] != "text/plain":
            raise ValueError("Expected text file")
        return item["name"], item["content"]
    if provider == "calendar":
        return item["summary"], "Meeting: " + item["start"]["dateTime"] + "\n" + item[
            "description"
        ]
    if provider == "gmail":
        payload = item["payload"]
        if payload["mimeType"] != "text/plain":
            raise ValueError("Only plain text is supported")
        title = next(
            (h["value"] for h in payload["headers"] if h["name"].lower() == "subject"),
            None,
        )
        data = payload["body"]["data"]
        return title, base64.b64decode(
            data + "=" * (-len(data) % 4), altchars=b"-_", validate=True
        ).decode()
    if provider == "jira":
        fields = item["fields"]
        return item["key"] + " · " + fields["summary"], "Status: " + fields["status"][
            "name"
        ] + "\n" + flatten(fields["description"])
    if provider == "notion":
        title = "".join(t["plain_text"] for t in item["properties"]["Name"]["title"])
        blocks = item["blocks"]
        if any(b["type"] != "paragraph" or b.get("has_children") for b in blocks):
            raise ValueError("Incomplete page")
        return title, "\n".join(
            "".join(t["plain_text"] for t in b["paragraph"]["rich_text"])
            for b in blocks
        )
    if provider == "ledger":
        lines = ["Project: " + item["project"]]
        for entry in item["periods"]:
            month = entry["month"]
            if (
                not re.fullmatch(r"20\d\d-(?:0[1-9]|1[0-2])", month)
                or type(entry["usd"]) is not int
                or not 0 <= entry["usd"] <= 10**12
            ):
                raise ValueError("Invalid monthly amount")
            lines.append(f"Revenue {month}: USD {entry['usd']}")
        return item["name"], "\n".join(lines)
    raise ValueError("Unsupported source")


def normalize(org, provider, raw):
    if raw["workspace"] != org or raw["provider"] != provider:
        raise ValueError("Source identity mismatch")
    item = raw["record"]
    op = raw["operation"]
    data = None
    if op in ("create", "edit"):
        title, body = content(provider, item)
        data = Content(title=title, body=body, author=raw["author"])
    return Change(
        event_id=raw["event"],
        changed_at=raw["time"],
        operation=op,
        external_id=item["id"],
        readers=raw.get("readers"),
        key=raw.get("key"),
        case_name=raw.get("case"),
        location=raw.get("location"),
        content=data,
    )
