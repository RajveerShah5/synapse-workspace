"""The sandbox reviewer needs sync health even when the first page fails."""

from alembic import op

revision = "0011"
down_revision = "0010"


def upgrade():
    op.execute("""
        CREATE POLICY lab_health ON sync_state FOR SELECT TO synapse_reader USING (
            org='github-lab' AND provider='github' AND org=current_setting('synapse.org',true)
            AND EXISTS (SELECT FROM memberships m WHERE m.org=sync_state.org AND m.user_id='reviewer')
        )
    """)


def downgrade():
    op.execute("DROP POLICY lab_health ON sync_state")
