"""Private meeting selections store references. Rendering requires current access."""

from alembic import op

revision = "0009"
down_revision = "0008"


def upgrade():
    op.execute("""
        CREATE TABLE meeting_plans (
            org text NOT NULL, requester text NOT NULL, case_name text NOT NULL,
            revision integer NOT NULL DEFAULT 1 CHECK (revision>0),
            evidence jsonb NOT NULL, selected jsonb NOT NULL,
            saved_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY(org,requester,case_name),
            FOREIGN KEY(org,requester) REFERENCES memberships ON DELETE CASCADE
        );
        ALTER TABLE meeting_plans ENABLE ROW LEVEL SECURITY;
        CREATE POLICY own_meetings ON meeting_plans TO synapse_coordinator USING (
            org=current_setting('synapse.org',true) AND requester=current_setting('synapse.viewer',true)
        );
        GRANT SELECT,INSERT,UPDATE ON meeting_plans TO synapse_coordinator;
    """)


def downgrade():
    op.execute("DROP TABLE meeting_plans")
