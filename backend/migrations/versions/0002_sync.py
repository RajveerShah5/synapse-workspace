"""Source checkpoints, event receipts, and a restricted ingest role."""

from alembic import op

revision = "0002"
down_revision = "0001"

TABLES = (
    "resources",
    "resource_versions",
    "access_grants",
    "sync_state",
    "sync_events",
)


def upgrade() -> None:
    op.execute("""
        ALTER TABLE resource_versions ADD COLUMN source_updated_at timestamptz;
        UPDATE resource_versions SET source_updated_at = occurred_at;
        CREATE TABLE sync_state (
            org text REFERENCES organizations NOT NULL,
            provider text NOT NULL,
            cursor_pos bigint NOT NULL DEFAULT 0 CHECK (cursor_pos >= 0),
            prefix_hash text NOT NULL DEFAULT '',
            status text NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending','partial','ready','failed')),
            last_success_at timestamptz,
            last_attempt_at timestamptz,
            error_code text,
            PRIMARY KEY (org, provider)
        );
        CREATE TABLE sync_events (
            org text NOT NULL,
            provider text NOT NULL,
            event_id text NOT NULL,
            fingerprint text NOT NULL,
            external_id text NOT NULL,
            operation text NOT NULL,
            changed_at timestamptz NOT NULL,
            result text NOT NULL,
            processed_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (org, provider, event_id),
            FOREIGN KEY (org, provider) REFERENCES sync_state
        );
        CREATE INDEX sync_event_times ON sync_events (org, provider, external_id, changed_at DESC);
        ALTER TABLE sync_state ENABLE ROW LEVEL SECURITY;
        ALTER TABLE sync_events ENABLE ROW LEVEL SECURITY;
        CREATE POLICY visible ON sync_state FOR SELECT TO synapse_reader USING (
            org = current_setting('synapse.org',true) AND EXISTS (
                SELECT FROM resources r WHERE r.org = sync_state.org AND r.provider = sync_state.provider
            )
        );
        GRANT SELECT(org, provider, status, last_success_at) ON sync_state TO synapse_reader;
        GRANT SELECT, INSERT ON resources, resource_versions, access_grants, sync_state, sync_events TO synapse_ingest;
        GRANT UPDATE (deleted_at) ON resources TO synapse_ingest;
        GRANT UPDATE ON sync_state TO synapse_ingest;
        GRANT DELETE ON access_grants TO synapse_ingest;
    """)
    for table in TABLES:
        op.execute(f"""CREATE POLICY ingest ON {table} TO synapse_ingest
                    USING (org = current_setting('synapse.org', true))""")


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP POLICY ingest ON {table}")
    op.execute("""
        REVOKE ALL ON resources, resource_versions, access_grants FROM synapse_ingest;
        DROP TABLE sync_events, sync_state;
        ALTER TABLE resource_versions DROP COLUMN source_updated_at;
    """)
