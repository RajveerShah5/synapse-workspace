"""Operator-only GitHub App device grant. Keep rotating credentials in memory."""

import json
import re
import time
from http.client import HTTPException, HTTPSConnection
from urllib.parse import urlencode

TOKEN_PATH = "/login/oauth/access_token"
DEVICE_PATH = "/login/device/code"
VERIFY = "https://github.com/login/device"


class GrantError(OSError):
    """Errors safe to show in the terminal."""


def exchange(path, fields):
    client = HTTPSConnection("github.com", timeout=15)
    try:
        client.request(
            "POST",
            path,
            urlencode(fields),
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
                "User-Agent": "Synapse-Synthetic-Lab",
            },
        )
        response = client.getresponse()
        body = response.read(16385)
        if response.status != 200 or len(body) > 16384:
            raise GrantError("Provider refused OAuth exchange")
        result = json.loads(body)
        if not isinstance(result, dict):
            raise GrantError("Invalid OAuth response")
        return result
    except (ValueError, OSError, HTTPException):
        raise GrantError("OAuth endpoint unavailable or invalid response") from None
    finally:
        client.close()


def string(payload, key, pattern):
    value = payload.get(key)
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise GrantError("Invalid OAuth field")
    return value


def duration(payload, key, maximum):
    value = payload.get(key)
    if type(value) is not int or not 0 < value <= maximum:
        raise GrantError("Invalid OAuth lifetime")
    return value


class DeviceGrant:
    def __init__(
        self, client_id, *, post=exchange, clock=time.monotonic, sleep=time.sleep
    ):
        if not re.fullmatch(r"[A-Za-z0-9._-]{5,128}", client_id):
            raise GrantError("Specify a GitHub App client ID")
        self.client_id = client_id
        self.post = post
        self.clock = clock
        self.sleep = sleep
        self.clear()

    def clear(self):
        self._access = None
        self._refresh = None
        self._renew_at = self._expires_at = 0

    def _accept(self, data):
        self.clear()
        if data.get("token_type") != "bearer" or data.get("error"):
            raise GrantError("OAuth grant refused. Sign in again.")
        access = string(data, "access_token", r"ghu_[A-Za-z0-9_]{8,512}")
        refresh = string(data, "refresh_token", r"ghr_[A-Za-z0-9_]{8,512}")
        lifetime = duration(data, "expires_in", 86400)
        validity = duration(data, "refresh_token_expires_in", 366 * 86400)
        now = self.clock()
        self._renew_at = now + lifetime - min(120, lifetime / 4)
        self._expires_at = now + validity
        self._access, self._refresh = access, refresh

    def authorize(self, prompt):
        self.clear()
        payload = self.post(DEVICE_PATH, {"client_id": self.client_id})
        if payload.get("verification_uri") != VERIFY:
            raise GrantError("Invalid device authorization destination")
        code = string(payload, "device_code", r"[a-zA-Z0-9_-]{20,256}")
        display = string(payload, "user_code", r"[A-Z0-9]{4}-[A-Z0-9]{4}")
        interval = duration(payload, "interval", 120)
        end = self.clock() + duration(payload, "expires_in", 1800)
        prompt(VERIFY, display)
        while self.clock() + interval < end:
            self.sleep(interval)
            if self.clock() >= end:
                break
            result = self.post(
                TOKEN_PATH,
                {
                    "client_id": self.client_id,
                    "device_code": code,
                    "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                },
            )
            if result.get("error") == "authorization_pending":
                continue
            if result.get("error") == "slow_down":
                interval += 5
                continue
            self._accept(result)
            return
        raise GrantError("Device sign-in expired")

    def token(self):
        if not self._refresh or self.clock() >= self._expires_at:
            self.clear()
            raise GrantError("Device sign-in required")
        if self.clock() >= self._renew_at:
            old = self._refresh
            self.clear()
            self._accept(
                self.post(
                    TOKEN_PATH,
                    {
                        "client_id": self.client_id,
                        "grant_type": "refresh_token",
                        "refresh_token": old,
                    },
                )
            )
        return self._access
