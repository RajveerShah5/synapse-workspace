import json

from sqlalchemy import Engine, text

from synapse.embedding import vector
from synapse.knowledge import extract


def derived(provider, external_id, author, title, body, occurred_at):
    return {
        "embedding": vector(title + "\n" + body),
        "facts": json.dumps(extract(provider, external_id, body, author, occurred_at)),
    }


def backfill(admin: Engine):
    with admin.begin() as conn:
        missing = (
            conn.execute(
                text("""
            SELECT v.org,v.resource_id,v.revision,r.provider,r.external_id,
                   v.author,v.title,v.body,v.occurred_at
            FROM resource_versions v JOIN resources r ON (v.org,v.resource_id)=(r.org,r.id)
            WHERE v.embedding IS NULL AND r.deleted_at IS NULL
        """)
            )
            .mappings()
            .all()
        )
        for row in missing:
            conn.execute(
                text("""
                UPDATE resource_versions SET embedding=CAST(:embedding AS vector), assertions=CAST(:facts AS jsonb)
                WHERE org=:org AND resource_id=:resource_id AND revision=:revision AND embedding IS NULL
            """),
                {
                    **row,
                    **derived(
                        row["provider"],
                        row["external_id"],
                        row["author"],
                        row["title"],
                        row["body"],
                        row["occurred_at"],
                    ),
                },
            )
