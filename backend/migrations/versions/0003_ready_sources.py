"""Withhold source content while a page or its grants are unresolved."""

from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade() -> None:
    # Keep source health visible even while its evidence is unavailable.
    op.execute("""
        CREATE POLICY ready_source ON resource_versions
        AS RESTRICTIVE FOR SELECT TO synapse_reader USING (
            EXISTS (
                SELECT FROM resources r
                JOIN sync_state s ON (s.org,s.provider)=(r.org,r.provider)
                WHERE (r.org,r.id)=(resource_versions.org,resource_versions.resource_id)
                  AND s.status='ready'
            )
        )
    """)


def downgrade() -> None:
    op.execute("DROP POLICY ready_source ON resource_versions")
