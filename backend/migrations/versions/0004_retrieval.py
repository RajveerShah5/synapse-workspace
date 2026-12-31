"""Keep all derived data under the same revision and its existing RLS policies."""

from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade():
    op.execute("""
        CREATE EXTENSION IF NOT EXISTS vector;
        ALTER TABLE resource_versions
          ADD COLUMN embedding vector(384),
          ADD COLUMN assertions jsonb NOT NULL DEFAULT '[]',
          ADD COLUMN terms tsvector GENERATED ALWAYS AS (
            setweight(to_tsvector('english', title),'A') ||
            setweight(to_tsvector('english', body),'B')
          ) STORED;
        CREATE INDEX search_terms ON resource_versions USING gin(terms);
    """)


def downgrade():
    op.execute(
        "ALTER TABLE resource_versions DROP COLUMN terms, DROP COLUMN assertions, DROP COLUMN embedding"
    )
