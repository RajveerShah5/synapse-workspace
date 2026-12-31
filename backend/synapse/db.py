import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from sqlalchemy import URL, Connection, Engine, create_engine, text


@dataclass(frozen=True)
class Viewer:
    org: str
    user: str


def database(admin: bool = False) -> Engine:
    url = URL.create(
        "postgresql+psycopg",
        username="synapse_admin" if admin else "synapse_reader",
        password=os.environ["ADMIN_PASSWORD" if admin else "READER_PASSWORD"],
        host=os.environ["SYNAPSE_DB_HOST"],
        database=os.environ["SYNAPSE_DB_NAME"],
    )
    return create_engine(url, pool_pre_ping=True, hide_parameters=True)


@contextmanager
def authorized(engine: Engine, viewer: Viewer) -> Iterator[Connection]:
    # Transaction-local settings cannot survive a return to the connection pool.
    with engine.begin() as conn:
        conn.execute(
            text("""
            SELECT set_config('synapse.org', :org, true),
                   set_config('synapse.viewer', :viewer, true)
        """),
            {"org": viewer.org, "viewer": viewer.user},
        )
        yield conn


def ingest_database() -> Engine:
    return create_engine(
        URL.create(
            "postgresql+psycopg",
            username="synapse_ingest",
            password=os.environ["INGEST_PASSWORD"],
            host=os.environ["SYNAPSE_DB_HOST"],
            database=os.environ["SYNAPSE_DB_NAME"],
        ),
        hide_parameters=True,
    )


def workflow_database(worker: bool = False) -> Engine:
    return create_engine(
        URL.create(
            "postgresql+psycopg",
            username="synapse_worker" if worker else "synapse_coordinator",
            password=os.environ[
                "WORKER_PASSWORD" if worker else "COORDINATOR_PASSWORD"
            ],
            host=os.environ["SYNAPSE_DB_HOST"],
            database=os.environ["SYNAPSE_DB_NAME"],
        ),
        pool_pre_ping=True,
        hide_parameters=True,
    )
