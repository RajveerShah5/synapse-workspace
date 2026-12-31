from alembic import context
from synapse.db import database

with database(admin=True).connect() as connection:
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()
