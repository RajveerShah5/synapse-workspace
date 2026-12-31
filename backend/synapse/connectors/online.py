"""Fixed-host transport and private Drive and Slack readers. No write methods."""

import json
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from http.client import HTTPSConnection
from urllib.parse import urlencode

from synapse.connectors.types import Content


@dataclass
class Document:
    id: str
    updated: datetime
    content: Content
    uri: str


def request(provider, path, token, *, raw=False):
    host = {
        "drive": "www.googleapis.com",
        "slack": "slack.com",
        "notion": "api.notion.com",
        "jira": "api.atlassian.com",
        "gmail": "gmail.googleapis.com",
        "calendar": "www.googleapis.com",
    }[provider]
    headers = {"Authorization": "Bearer " + token}
    if provider == "notion":
        headers["Notion-Version"] = "2026-12-01"
    if not token or not re.fullmatch(r"[A-Za-z0-9_.~-]{8,4096}", token):
        raise ValueError("Missing credential")
    for attempt in range(3):
        client = HTTPSConnection(host, timeout=12)
        try:
            client.request("GET", path, headers=headers)
            response = client.getresponse()
            if response.status in (429, 502, 503, 504) and attempt < 2:
                delay = int(response.getheader("Retry-After", str(2**attempt)))
                if 0 < delay <= 15:
                    time.sleep(delay)
                    continue
            if response.status != 200:
                raise OSError("Provider request refused")
            body = response.read(1048577)
            if len(body) > 1048576:
                raise ValueError("Oversized response")
            return body.decode("utf8") if raw else json.loads(body)
        finally:
            client.close()
    raise OSError("Retry limit")


def validate_metadata(file_id, meta):
    if (
        meta["id"] != file_id
        or meta["name"] != "Synapse-Atlas-fixture.txt"
        or meta["mimeType"] != "text/plain"
        or meta["shared"] is not False
        or meta.get("trashed", False) is not False
    ):
        raise ValueError("Unexpected Drive document")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{6,200}", file_id):
        raise ValueError("Invalid file identifier")


def drive_document(file_id, meta, body):
    validate_metadata(file_id, meta)
    if not body.rstrip().endswith("Synthetic test fixture.") or len(body) > 32000:
        raise ValueError("Expected a marked synthetic file")
    updated = datetime.fromisoformat(meta["modifiedTime"])
    if not updated.tzinfo:
        raise ValueError("Expected timestamp")
    return [
        Document(
            file_id,
            updated,
            Content(author="Fixture author", title=meta["name"], body=body),
            "https://drive.google.com/open?id=" + file_id,
        )
    ]


def drive(file_id, token):
    path = "/drive/v3/files/" + file_id

    def metadata():
        return request(
            "drive",
            path + "?fields=id,name,mimeType,shared,trashed,modifiedTime,version",
            token,
        )

    before = metadata()
    validate_metadata(file_id, before)
    body = request("drive", path + "?alt=media", token, raw=True)
    if before != metadata():
        raise ValueError("Drive revision changed")
    return drive_document(file_id, before, body)


def slack(channel, token):
    def check():
        answer = request(
            "slack", "/api/conversations.info?" + urlencode({"channel": channel}), token
        )
        info = answer["channel"]
        if (
            not answer["ok"]
            or info["id"] != channel
            or info["name"] != "synapse-fixture-lab"
            or info["is_private"] is not True
            or info["is_member"] is not True
            or info.get("is_shared") is not False
            or info.get("is_archived") is not False
        ):
            raise ValueError("Unexpected channel")

    check()
    docs = []
    cursor = ""
    seen = set()
    for _ in range(10):
        params = {"channel": channel, "limit": "15"}
        if cursor:
            params["cursor"] = cursor
        result = request(
            "slack", "/api/conversations.history?" + urlencode(params), token
        )
        if not result["ok"] or not isinstance(result["messages"], list):
            raise ValueError("Channel unavailable")
        for message in result["messages"]:
            if message.get("subtype") in (
                "channel_join",
                "group_join",
                "channel_leave",
                "group_leave",
            ):
                continue
            body = message["text"]
            ts = message["ts"]
            if (
                not re.fullmatch(r"\d{10}\.\d{6}", ts)
                or message.get("subtype")
                or not body.rstrip().endswith("Synthetic test fixture.")
                or len(body) > 32000
            ):
                raise ValueError("Unexpected Slack message")
            updated = datetime.fromtimestamp(
                float(message.get("edited", {}).get("ts", ts)), UTC
            )
            docs.append(
                Document(
                    channel + "/" + ts,
                    updated,
                    Content(
                        author="Fixture author",
                        title=body.splitlines()[0][:120],
                        body=body,
                    ),
                    "https://slack.com/app_redirect?channel=" + channel,
                )
            )
        cursor = result.get("response_metadata", {}).get("next_cursor", "")
        if not cursor:
            if result.get("has_more"):
                raise ValueError("Missing page")
            check()
            return docs
        if cursor in seen or len(cursor) > 1024:
            raise ValueError("Repeated page")
        seen.add(cursor)
    raise ValueError("Too many pages")
