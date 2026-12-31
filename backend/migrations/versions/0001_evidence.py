"""Synthetic identities and grant-scoped evidence."""

from alembic import op

revision = "0001"
down_revision = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE organizations (
            id text PRIMARY KEY,
            name text NOT NULL
        );
        CREATE TABLE memberships (
            org text REFERENCES organizations NOT NULL,
            user_id text NOT NULL,
            display_name text NOT NULL,
            role text NOT NULL,
            PRIMARY KEY (org, user_id)
        );
        CREATE TABLE resources (
            org text REFERENCES organizations NOT NULL,
            id text NOT NULL,
            provider text NOT NULL CHECK (provider IN ('slack','github')),
            external_id text NOT NULL,
            location text NOT NULL,
            source_uri text NOT NULL,
            case_name text NOT NULL,
            deleted_at timestamptz,
            PRIMARY KEY (org, id),
            UNIQUE (org, provider, external_id)
        );
        CREATE TABLE resource_versions (
            org text NOT NULL,
            resource_id text NOT NULL,
            revision integer NOT NULL CHECK (revision > 0),
            occurred_at timestamptz NOT NULL,
            ingested_at timestamptz NOT NULL DEFAULT now(),
            author text NOT NULL,
            title text NOT NULL,
            body text NOT NULL,
            PRIMARY KEY (org, resource_id, revision),
            FOREIGN KEY (org, resource_id) REFERENCES resources
        );
        CREATE TABLE access_grants (
            org text NOT NULL,
            user_id text NOT NULL,
            resource_id text NOT NULL,
            PRIMARY KEY (org, user_id, resource_id),
            FOREIGN KEY (org, user_id) REFERENCES memberships,
            FOREIGN KEY (org, resource_id) REFERENCES resources
        );
    """)
    tenant = "current_setting('synapse.org', true)"
    user = "current_setting('synapse.viewer', true)"
    own = f"org = {tenant} AND user_id = {user}"
    policies = {
        "memberships": own,
        "organizations": f"""id = {tenant} AND EXISTS (SELECT FROM memberships)""",
        "access_grants": own,
        "resources": f"""org = {tenant} AND deleted_at IS NULL AND EXISTS (
            SELECT FROM access_grants g
            WHERE g.org = resources.org AND g.resource_id = resources.id
        )""",
        "resource_versions": f"""org = {tenant} AND EXISTS (
            SELECT FROM resources r
            WHERE r.org = resource_versions.org AND r.id = resource_versions.resource_id
        )""",
    }
    for table, condition in policies.items():
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY visible ON {table} FOR SELECT TO synapse_reader USING ({condition})"
        )
        op.execute(f"GRANT SELECT ON {table} TO synapse_reader")


def downgrade() -> None:
    op.execute(
        "DROP TABLE access_grants, resource_versions, resources, memberships, organizations"
    )
