"""Bound evidence freshness even when a lab poller stops."""

from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade():
    op.execute("""
        CREATE POLICY lab_expiry ON resource_versions AS RESTRICTIVE FOR SELECT TO synapse_reader
        USING (org <> 'github-lab' OR EXISTS (
          SELECT 1 FROM sync_state s WHERE s.org=resource_versions.org AND s.provider='github'
          AND s.last_success_at>statement_timestamp()-interval '15 minutes'
        ))
    """)


def downgrade():
    op.execute("DROP POLICY lab_expiry ON resource_versions")
