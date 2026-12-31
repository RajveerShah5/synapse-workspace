"""Only bootstrap can issue a credential. The session service can exchange it."""

from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade():
    op.execute("""
        CREATE TABLE access_keys (
            org text NOT NULL, user_id text NOT NULL, digest bytea UNIQUE NOT NULL,
            PRIMARY KEY (org,user_id),
            FOREIGN KEY (org,user_id) REFERENCES memberships ON DELETE CASCADE
        );
        CREATE TABLE browser_sessions (
            token_hash bytea PRIMARY KEY,
            credential bytea REFERENCES access_keys(digest) ON DELETE CASCADE NOT NULL,
            binding uuid NOT NULL DEFAULT gen_random_uuid(),
            expires_at timestamptz NOT NULL DEFAULT now() + interval '8 hours'
        );
        CREATE INDEX session_expiry ON browser_sessions(expires_at);
        CREATE INDEX session_owner ON browser_sessions(credential);
        GRANT SELECT ON access_keys TO synapse_auth;
        GRANT SELECT, DELETE, INSERT(token_hash,credential) ON browser_sessions TO synapse_auth;
    """)


def downgrade():
    op.execute("DROP TABLE browser_sessions, access_keys")
