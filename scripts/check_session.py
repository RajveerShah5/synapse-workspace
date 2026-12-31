"""Exercise actual login, source health and logout without logging login material."""

import json
import os
import sys
from http.client import HTTPConnection
from pathlib import Path

if "--compose" in sys.argv:
    config = dict(
        line.split("=", 1)
        for line in Path(".env").read_text().splitlines()
        if "=" in line
    )
    key = config["SYNAPSE_KEY_NORTHSTAR_MAYA"]
else:
    key = Path(".local/northstar_maya.key").read_text().strip()
client = HTTPConnection(
    "127.0.0.1",
    int(os.environ.get("SYNAPSE_PORT", "8010")),
    timeout=50 if "--model" in sys.argv else 8,
)
headers = {"X-Synapse-Action": "review", "Content-Type": "application/json"}


def call(path, payload=None, status=200):
    client.request(
        "POST" if payload is not None else "GET",
        "/api/" + path,
        json.dumps(payload) if payload is not None else None,
        headers,
    )
    res = client.getresponse()
    assert res.status == status, (path, res.status)
    if path == "session/login":
        headers["Cookie"] = res.getheader("Set-Cookie").split(";")[0]
    return json.loads(res.read())


call("me", status=401)
call("session/login", {"key": key})
profile = call("me")
assert profile["display_name"] == "Maya Patel"
headers["X-Synapse-Session"] = profile["session"]
rows = call("sources")
assert len(rows) == 2
assert any(row["status"] == "partial" for row in rows) == ("--partial" in sys.argv)
if "--model" in sys.argv:
    result = call(
        "investigate",
        {
            "question": "Why did the Acme Salesforce sync fail again?",
            "local_model": True,
        },
    )
    model = result["trace"]["model"]
    assert (
        model and model.get("input_tokens", 0) > 0 and model.get("output_tokens", 0) > 0
    ), "Local model unavailable"
    sources = {row["id"]: row for row in result["sources"]}
    assert "internal-review" not in sources
    assert result["findings"]
    for finding in result["findings"]:
        row = sources[finding["source"]]
        assert row["revision"] == finding["revision"]
        assert (
            finding["quote"] == row[finding["field"]][finding["start"] : finding["end"]]
        )
    selected = sum(f["label"] == "Selected passage" for f in result["findings"])
    print(
        f"Local model responded. Verified {len(result['findings'])} citations including {selected} model selections."
    )
call("session/logout", {})
call("me", status=401)
print("Sign in, identity, source health, and session revocation passed.")
