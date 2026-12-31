"""Invalidate early prototype vectors pooled over padding tokens. Bootstrap re-encodes."""

from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade():
    op.execute(
        "UPDATE resource_versions SET embedding=NULL WHERE embedding IS NOT NULL"
    )


def downgrade():
    # Older invalid vectors should never be restored.
    pass
