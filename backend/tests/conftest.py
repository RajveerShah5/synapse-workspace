import os
from uuid import uuid4

import pytest
from synapse.api import create_app
from synapse.bootstrap import prepare
from synapse.db import Viewer, database


@pytest.fixture(scope="module", autouse=False)
def cluster():
    db = "test_synapse_" + uuid4().hex
    control = database(admin=True)
    with control.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql(f"CREATE DATABASE {db}")
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("SYNAPSE_DB_NAME", db)
            try:
                prepare()
                yield
            finally:
                conn.exec_driver_sql(f"DROP DATABASE {db} WITH (FORCE)")


def member_app():
    """Inject test identities only within pytest. The server always requires a session."""
    viewer = Viewer(os.environ["DEMO_ORG"], os.environ["DEMO_USER"])
    app = create_app()
    app.dependency_overrides[app.state.current_member] = lambda: viewer
    return app
