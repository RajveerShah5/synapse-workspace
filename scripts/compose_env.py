"""Add missing Compose credentials without changing existing passwords."""

import os
import secrets
from pathlib import Path

os.umask(0o077)
path = Path(__file__).resolve().parents[1] / ".env"
text = path.read_text() if path.exists() else ""
names = {line.partition("=")[0].strip() for line in text.splitlines()}
with path.open("a") as env:
    if text and not text.endswith("\n"):
        env.write("\n")
    for role in ("AUTH", "ADMIN", "INGEST", "READER", "COORDINATOR", "WORKER"):
        key = role + "_PASSWORD"
        if key not in names:
            env.write(f"{key}={secrets.token_hex(32)}\n")
    for name in (
        "NORTHSTAR_MAYA",
        "NORTHSTAR_NOAH",
        "NORTHSTAR_SARAH",
        "MERIDIAN_MAYA",
        "GITHUB_LAB_REVIEWER",
        "SUMMIT_LEE",
        "SUMMIT_KAI",
        "WESTHAVEN_ADA",
        "WESTHAVEN_IVY",
        "WESTHAVEN_BEN",
        "INTAKE_REVIEWER",
        "SOLSTICE_RILEY",
        "SOLSTICE_SAM",
    ):
        key = "SYNAPSE_KEY_" + name
        if key not in names:
            env.write(f"{key}={secrets.token_hex(32)}\n")
