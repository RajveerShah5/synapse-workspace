"""Let members narrow the evidence visible in their own workspace."""

from alembic import op

revision = "0010"
down_revision = "0009"


def upgrade():
    op.execute("""
        CREATE TABLE excluded_sources (
            org text NOT NULL,
            user_id text NOT NULL,
            provider text NOT NULL CHECK (provider IN ('slack','github')),
            PRIMARY KEY (org,user_id,provider),
            FOREIGN KEY (org,user_id) REFERENCES memberships ON DELETE CASCADE
        );
        ALTER TABLE excluded_sources ENABLE ROW LEVEL SECURITY;
        CREATE POLICY own_scope ON excluded_sources TO synapse_reader USING (
            org=current_setting('synapse.org',true) AND user_id=current_setting('synapse.viewer',true)
        );
        GRANT SELECT ON excluded_sources TO synapse_reader;
        GRANT INSERT, DELETE ON excluded_sources TO synapse_coordinator;
        GRANT SELECT(last_attempt_at) ON sync_state TO synapse_reader;

        CREATE POLICY personal_sources ON resource_versions AS RESTRICTIVE
        FOR SELECT TO synapse_reader USING (NOT EXISTS (
            SELECT 1 FROM resources r JOIN excluded_sources e
            ON (r.org,r.provider)=(e.org,e.provider)
            WHERE (r.org,r.id)=(resource_versions.org,resource_versions.resource_id)
        ));
    """)


def downgrade():
    op.execute("""
        DROP POLICY personal_sources ON resource_versions;
        REVOKE SELECT(last_attempt_at) ON sync_state FROM synapse_reader;
        DROP TABLE excluded_sources;
    """)
