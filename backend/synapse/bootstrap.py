"""Prepare synthetic identities and schema separately from the read-only API."""

import json
import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy import text

from synapse.auth import provision
from synapse.db import Viewer, database
from synapse.indexing import backfill
from synapse.sync import initial_import

ROOT = Path(__file__).resolve().parents[2]


def prepare() -> None:
    admin = database(admin=True)
    with admin.begin() as conn:
        for role, env in (
            ("synapse_auth", "AUTH_PASSWORD"),
            ("synapse_reader", "READER_PASSWORD"),
            ("synapse_ingest", "INGEST_PASSWORD"),
            ("synapse_coordinator", "COORDINATOR_PASSWORD"),
            ("synapse_worker", "WORKER_PASSWORD"),
        ):
            if not conn.scalar(
                text("SELECT 1 FROM pg_roles WHERE rolname=:role"), {"role": role}
            ):
                conn.connection.driver_connection.execute(
                    sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                        sql.Identifier(role), sql.Literal(os.environ[env])
                    )
                )
        conn.execute(
            text("GRANT synapse_reader TO synapse_coordinator, synapse_worker")
        )
    command.upgrade(Config(str(ROOT / "backend/alembic.ini")), "head")
    data = json.loads((ROOT / "datasets/foundation.json").read_text())
    with admin.begin() as conn:
        for org in data:
            inserted = conn.scalar(
                text("""
                INSERT INTO organizations VALUES (:org,:name)
                ON CONFLICT DO NOTHING RETURNING id
            """),
                {"org": org["id"], "name": org["name"]},
            )
            if inserted:
                for user, name, role in org["members"]:
                    conn.execute(
                        text("INSERT INTO memberships VALUES (:org,:user,:name,:role)"),
                        {"org": org["id"], "user": user, "name": name, "role": role},
                    )
            for user, _, _ in org["members"]:
                name = f"{org['id']}_{user}".upper().replace("-", "_")
                key = os.getenv("SYNAPSE_KEY_" + name)
                if key:
                    provision(
                        conn,
                        Viewer(org["id"], user),
                        key,
                        rotate=os.getenv("SYNAPSE_ROTATE") == name,
                    )
    backfill(admin)
    admin.dispose()
    initial_import()


if __name__ == "__main__":
    prepare()
