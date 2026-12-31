import hmac
import json
import time
from http.client import HTTPConnection

from synapse.slack_events import Events, listen


def test_local_events_recheck_scope_and_coalesce():
    events = Events("C900100", "synthetic-signing-secret")
    with listen(events, 0) as port:

        def send(payload, valid=True, age=0):
            body = json.dumps(payload).encode()
            stamp = str(int(time.time()) - age)
            sig = (
                "v0="
                + hmac.digest(
                    events.secret, b"v0:" + stamp.encode() + b":" + body, "sha256"
                ).hex()
            )
            client = HTTPConnection("127.0.0.1", port, timeout=4)
            client.request(
                "POST",
                "/events",
                body,
                {
                    "X-Slack-Request-Timestamp": stamp,
                    "X-Slack-Signature": sig if valid else "invalid",
                },
            )
            res = client.getresponse()
            data = json.loads(res.read())
            client.close()
            return res.status, data

        event = {
            "type": "event_callback",
            "event_id": "evt-one",
            "event": {"channel": "C900100", "text": "untrusted"},
        }
        assert send({"type": "url_verification", "challenge": "demo"}) == (
            200,
            {"challenge": "demo"},
        )
        assert send(event, False)[0] == 401 and send(event, age=600)[0] == 401
        assert send(event | {"event": {"channel": "unrelated"}}) == (200, {})
        assert not events.wake.is_set()
        assert send(event) == (200, {}) and events.wake.is_set()
        events.wake.clear()
        assert send(event) == (200, {}) and not events.wake.is_set()
