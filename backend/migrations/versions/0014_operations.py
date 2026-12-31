"""Private, append-only review history and a worker liveness signal."""

from alembic import op

revision = "0014"
down_revision = "0013"


def upgrade():
    op.execute("""
        CREATE TABLE review_events (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            org text NOT NULL, user_id text NOT NULL,
            kind text NOT NULL CHECK (kind IN ('acknowledge','read','approve','mute')),
            fingerprint text NOT NULL CHECK (length(fingerprint)=64),
            enabled boolean NOT NULL, occurred_at timestamptz DEFAULT clock_timestamp() NOT NULL,
            FOREIGN KEY(org,user_id) REFERENCES memberships ON DELETE CASCADE
        );
        CREATE INDEX personal_history ON review_events(org,user_id,kind,fingerprint,id DESC);
        ALTER TABLE review_events ENABLE ROW LEVEL SECURITY;
        CREATE POLICY private_events ON review_events TO synapse_coordinator USING (
            org=current_setting('synapse.org',true) AND user_id=current_setting('synapse.viewer',true)
        );
        GRANT SELECT, INSERT ON review_events TO synapse_coordinator;
        CREATE TABLE worker_heartbeat (
            id boolean PRIMARY KEY CHECK(id), last_seen timestamptz NOT NULL
        );
        INSERT INTO worker_heartbeat VALUES (true,'epoch');
        GRANT SELECT ON worker_heartbeat TO synapse_coordinator;
        GRANT UPDATE(last_seen) ON worker_heartbeat TO synapse_worker;
    """)


def downgrade():
    op.execute("DROP TABLE review_events,worker_heartbeat")
