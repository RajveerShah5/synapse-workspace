"""Additional source types, expiring sandbox evidence and private question history."""

from alembic import op

revision = "0015"
down_revision = "0014"


def providers(values):
    for table in ("resources", "excluded_sources"):
        op.execute(
            f"ALTER TABLE {table} DROP CONSTRAINT {table}_provider_check, ADD CONSTRAINT {table}_provider_check CHECK (provider IN ({values}))"
        )


def upgrade():
    providers("'slack','github','drive','calendar','gmail','jira','notion','ledger'")
    op.execute("""
    CREATE POLICY inbox_health ON sync_state FOR SELECT TO synapse_reader USING (
        org='intake' AND org=current_setting('synapse.org',true) AND
        EXISTS (SELECT FROM memberships m WHERE m.org=sync_state.org AND m.user_id='reviewer')
    );
    CREATE POLICY inbox_expiry ON resource_versions AS RESTRICTIVE FOR SELECT TO synapse_reader
    USING (org <> 'intake' OR EXISTS (
       SELECT FROM resources r JOIN sync_state s USING(org,provider)
       WHERE r.org=resource_versions.org AND r.id=resource_versions.resource_id
         AND s.last_success_at > statement_timestamp()-interval '15 minutes'
    ));
    CREATE TABLE saved_questions (
        id uuid PRIMARY KEY, org text NOT NULL, user_id text NOT NULL,
        question text NOT NULL CHECK(length(question) BETWEEN 3 AND 600),
        context jsonb, snapshot text NOT NULL, outcome text CHECK(outcome IN ('helpful','incorrect','incomplete')),
        created_at timestamptz DEFAULT clock_timestamp() NOT NULL,
        FOREIGN KEY(org,user_id) REFERENCES memberships ON DELETE CASCADE
    );
    CREATE INDEX question_history ON saved_questions (org,user_id,created_at DESC);
    ALTER TABLE saved_questions ENABLE ROW LEVEL SECURITY;
    CREATE POLICY personal ON saved_questions TO synapse_coordinator USING (
        org=current_setting('synapse.org',true) AND user_id=current_setting('synapse.viewer',true)
    );
    GRANT SELECT,INSERT,DELETE,UPDATE(outcome) ON saved_questions TO synapse_coordinator;
    """)


def downgrade():
    op.execute(
        "DROP TABLE saved_questions; DROP POLICY inbox_health ON sync_state; DROP POLICY inbox_expiry ON resource_versions"
    )
    providers("'slack','github'")
