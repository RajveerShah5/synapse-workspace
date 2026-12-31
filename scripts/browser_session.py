"""Test-only login helper for local synthetic members."""

import os
from pathlib import Path

BASE = "http://127.0.0.1:" + os.environ.get("SYNAPSE_PORT", "8010")


def sign_in(page, member="northstar_maya", fragment=""):
    page.goto(BASE + "/" + fragment)
    key = member_key(member)
    page.get_by_label("Access key", exact=True).fill(key)
    page.get_by_role("button", name="Sign in", exact=True).click()
    page.locator("aside .user").wait_for(state="attached")


def member_key(member):
    if os.environ.get("SYNAPSE_TEST_COMPOSE") == "1":
        prefix = "SYNAPSE_KEY_" + member.upper().replace("-", "_") + "="
        return next(
            line.removeprefix(prefix)
            for line in Path(".env").read_text().splitlines()
            if line.startswith(prefix)
        )
    return Path(".local", member + ".key").read_text().strip()
