"""Support targeted issue lookups without a workspace scan."""

from alembic import op

revision = "0012"
down_revision = "0011"


def upgrade():
    op.execute("""CREATE INDEX issue_lookup ON resources (org,split_part(external_id,'/',-1))
                 WHERE provider='github' AND deleted_at IS NULL""")


def downgrade():
    op.execute("DROP INDEX issue_lookup")
