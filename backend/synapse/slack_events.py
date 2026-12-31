"""Optional loopback Slack Events listener. Only trigger a fresh authorized inventory."""

import hmac
import json
import re
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer


class Events:
    def __init__(self, channel, secret):
        if not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", secret):
            raise ValueError("Supply a Slack app signing secret")
        self.secret = secret.encode()
        self.channel = channel
        self.wake = threading.Event()
        self.recent = OrderedDict()

    def receive(self, stamp, signature, body):
        if not re.fullmatch(r"\d{10}", stamp) or abs(time.time() - int(stamp)) > 300:
            return 401, {}
        expected = (
            "v0="
            + hmac.digest(
                self.secret, b"v0:" + stamp.encode() + b":" + body, "sha256"
            ).hex()
        )
        if not signature.isascii() or not hmac.compare_digest(signature, expected):
            return 401, {}
        try:
            data = json.loads(body)
            if data["type"] == "url_verification" and isinstance(
                data["challenge"], str
            ):
                return 200, {"challenge": data["challenge"]}
            event = data["event"]
            event_id = data["event_id"]
            if not isinstance(event_id, str) or not 0 < len(event_id) <= 128:
                return 400, {}
            if data["type"] != "event_callback" or event.get("channel") != self.channel:
                return 200, {}
            if event_id not in self.recent:
                self.recent[event_id] = None
                if len(self.recent) > 1024:
                    self.recent.popitem(last=False)
                self.wake.set()
            return 200, {}
        except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
            return 400, {}


@contextmanager
def listen(events, port):
    class Handler(BaseHTTPRequestHandler):
        timeout = 3

        def log_message(self, *_):
            pass

        def do_POST(self):
            length = self.headers.get("Content-Length", "")
            if (
                self.path != "/events"
                or not re.fullmatch(r"[0-9]{1,6}", length)
                or int(length) > 65536
                or "Transfer-Encoding" in self.headers
            ):
                self.send_error(400)
                return
            code, payload = events.receive(
                self.headers.get("X-Slack-Request-Timestamp", ""),
                self.headers.get("X-Slack-Signature", ""),
                self.rfile.read(int(length)),
            )
            response = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response)))
            self.end_headers()
            self.wfile.write(response)

    with HTTPServer(("127.0.0.1", port), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()
