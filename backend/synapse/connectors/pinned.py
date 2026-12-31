"""One approved Atlas fixture per service. No listing of accounts or collections."""

import re
from datetime import UTC, datetime
from urllib.parse import urlencode
from uuid import UUID

from synapse.connectors.online import Document, drive, request, slack
from synapse.connectors.types import Content
from synapse.connectors.workspace import content

PREFIX = "[Synapse fixture] "


def record(provider, external, item, updated, uri):
    title, body = content(provider, item)
    fixture_title = title.partition(" · ")[2] if provider == "jira" else title
    if (
        not fixture_title.startswith(PREFIX)
        or not body.rstrip().endswith("Synthetic test fixture.")
        or "Project: Atlas" not in body.splitlines()
        or len(body) > 32000
    ):
        raise ValueError("Expected a marked Atlas fixture")
    if updated.tzinfo is None:
        raise ValueError("Missing time zone")
    return [
        Document(
            external,
            updated,
            Content(title=title, body=body, author="Fixture author"),
            uri,
        )
    ]


def gmail(message, token):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{6,128}", message):
        raise ValueError("Expected a Gmail message ID")
    item = request(
        "gmail", "/gmail/v1/users/me/messages/" + message + "?format=full", token
    )
    if (
        item["id"] != message
        or "DRAFT" not in item["labelIds"]
        or "TRASH" in item["labelIds"]
        or item["payload"].get("parts")
    ):
        raise ValueError("Expected one unsent plain-text draft")
    return record(
        "gmail",
        message,
        item,
        datetime.fromtimestamp(int(item["internalDate"]) / 1000, UTC),
        "https://mail.google.com/mail/u/0/#drafts/" + message,
    )


def calendar(event, token):
    if not re.fullmatch(r"[a-v0-9]{6,200}", event):
        raise ValueError("Expected a Calendar event ID")
    item = request("calendar", "/calendar/v3/calendars/primary/events/" + event, token)
    if item["id"] != event:
        raise ValueError("Event identity mismatch")
    if item["status"] == "cancelled":
        return []
    if (
        item.get("visibility") != "private"
        or item.get("attendees")
        or item.get("attendeesOmitted")
        or item.get("recurrence")
        or item.get("recurringEventId")
        or item["organizer"].get("self") is not True
    ):
        raise ValueError("Expected a single private event without attendees")
    return record(
        "calendar",
        event,
        item,
        datetime.fromisoformat(item["updated"]),
        "https://www.googleapis.com/calendar/v3/calendars/primary/events/" + event,
    )


def jira(binding, token):
    cloud, _, issue = binding.partition("_")
    cloud = str(UUID(cloud))
    if not re.fullmatch("[1-9][0-9]{1,19}", issue):
        raise ValueError("Expected a Jira issue ID")
    path = f"/ex/jira/{cloud}/rest/api/3/issue/{issue}"
    item = request("jira", path + "?fields=summary,description,status,updated", token)
    if item["id"] != issue or not re.fullmatch("SYN-[1-9][0-9]*", item["key"]):
        raise ValueError("Expected an issue in the SYN fixture project")
    return record(
        "jira",
        binding,
        item,
        datetime.fromisoformat(item["fields"]["updated"]),
        "https://api.atlassian.com" + path,
    )


def notion(binding, token):
    page = str(UUID(binding))
    path = "/v1/pages/" + page
    info = request("notion", path, token)
    if info["id"] != page or info["object"] != "page":
        raise ValueError("Unexpected page")
    if info.get("in_trash") or info.get("archived"):
        return []
    cursor = None
    seen = set()
    blocks = []
    for _ in range(8):
        params = {"page_size": 50}
        if cursor:
            params["start_cursor"] = cursor
        response = request(
            "notion", "/v1/blocks/" + page + "/children?" + urlencode(params), token
        )
        for block in response["results"]:
            if block["id"] in seen or block["parent"].get("page_id") != page:
                raise ValueError("Unstable or nested block")
            seen.add(block["id"])
            blocks.append(block)
        if response["has_more"] is False:
            after = request("notion", path, token)
            # Request IDs and temporary URLs may vary on otherwise identical reads.
            if any(
                info.get(field) != after.get(field)
                for field in (
                    "id",
                    "object",
                    "last_edited_time",
                    "archived",
                    "in_trash",
                    "parent",
                )
            ) or (info["properties"]["Name"] != after["properties"]["Name"]):
                raise ValueError("Notion page changed")
            return record(
                "notion",
                binding,
                info | {"blocks": blocks},
                datetime.fromisoformat(info["last_edited_time"]),
                "https://www.notion.so/" + page.replace("-", ""),
            )
        cursor = response["next_cursor"]
        if not cursor or not isinstance(cursor, str) or len(cursor) > 512:
            raise ValueError("Missing cursor")
    raise ValueError("Page too long")


READERS = {
    "drive": drive,
    "slack": slack,
    "notion": notion,
    "jira": jira,
    "gmail": gmail,
    "calendar": calendar,
}
