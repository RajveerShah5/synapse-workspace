"""Apply normalized changes inside the caller's page transaction."""

from hashlib import sha256

from sqlalchemy import Connection, text

from synapse.connectors.types import Change
from synapse.indexing import derived


def apply_change(
    conn: Connection,
    org: str,
    provider: str,
    change: Change,
    *,
    source_uri=None,
    occurred_at=None,
    updated_at=None,
) -> str:
    fingerprint = sha256(change.model_dump_json().encode()).hexdigest()
    row = {
        "org": org,
        "provider": provider,
        "external_id": change.external_id,
        "event_id": change.event_id,
        "fingerprint": fingerprint,
        "changed_at": change.changed_at,
        "updated": updated_at or change.changed_at,
        "occurred": occurred_at or change.changed_at,
        "operation": change.operation,
    }
    seen = conn.scalar(
        text("""
        SELECT fingerprint FROM sync_events
        WHERE org=:org AND provider=:provider AND event_id=:event_id
    """),
        row,
    )
    if seen:
        if seen != fingerprint:
            raise ValueError("Conflicting event ID")
        return "duplicate"

    last = conn.scalar(
        text("""
        SELECT max(changed_at) FROM sync_events
        WHERE org=:org AND provider=:provider AND external_id=:external_id
    """),
        row,
    )
    if last and change.changed_at < last:
        raise ValueError("Out-of-order event")

    resource = conn.execute(
        text("""
        SELECT id, deleted_at FROM resources
        WHERE org=:org AND provider=:provider AND external_id=:external_id
    """),
        row,
    ).one_or_none()
    if change.operation == "create":
        if resource:
            # Adopt a milestone-1 snapshot without restoring removed readers or data.
            if resource.id != change.key or last:
                raise ValueError("Conflicting source identity")
            result = "adopted"
        else:
            row.update(
                id=change.key,
                location=change.location,
                case_name=change.case_name,
                uri=source_uri or f"fixture://{org}/{provider}/{change.external_id}",
            )
            conn.execute(
                text("""
                INSERT INTO resources (org,id,provider,external_id,location,source_uri,case_name)
                VALUES (:org,:id,:provider,:external_id,:location,:uri,:case_name)
            """),
                row,
            )
            result = append_version(conn, row, change)
            replace_access(conn, row, change)
    else:
        if not resource or resource.deleted_at:
            raise ValueError("Expected a live resource")
        row["id"] = resource.id
        if change.operation == "edit":
            result = append_version(conn, row, change)
        elif change.operation == "access":
            replace_access(conn, row, change)
            result = "access"
        else:
            conn.execute(
                text("""
                UPDATE resources SET deleted_at=:changed_at WHERE org=:org AND id=:id
            """),
                row,
            )
            replace_access(conn, row, change)
            result = "deleted"
    conn.execute(
        text("""
        INSERT INTO sync_events (org,provider,event_id,fingerprint,external_id,operation,changed_at,result)
        VALUES (:org,:provider,:event_id,:fingerprint,:external_id,:operation,:changed_at,:result)
    """),
        {**row, "result": result},
    )
    return result


def append_version(conn: Connection, row: dict, change: Change) -> str:
    content = change.content
    if not content:
        raise ValueError("Expected content")
    previous = conn.execute(
        text("""
        SELECT revision, occurred_at, author, title, body
        FROM resource_versions WHERE org=:org AND resource_id=:id
        ORDER BY revision DESC LIMIT 1
    """),
        row,
    ).one_or_none()
    if previous and (previous.author, previous.title, previous.body) == (
        content.author,
        content.title,
        content.body,
    ):
        return "unchanged"
    conn.execute(
        text("""
        INSERT INTO resource_versions
            (org,resource_id,revision,occurred_at,source_updated_at,author,title,body,embedding,assertions)
        VALUES (:org,:id,:revision,:occurred,:updated,:author,:title,:body,CAST(:embedding AS vector),CAST(:facts AS jsonb))
    """),
        {
            **row,
            **content.model_dump(),
            **derived(
                row["provider"],
                row["external_id"],
                content.author,
                content.title,
                content.body,
                previous.occurred_at if previous else row["occurred"],
            ),
            "revision": previous.revision + 1 if previous else 1,
            "occurred": previous.occurred_at if previous else row["occurred"],
        },
    )
    return "edited" if previous else "created"


def replace_access(conn: Connection, row: dict, change: Change) -> None:
    conn.execute(
        text("DELETE FROM access_grants WHERE org=:org AND resource_id=:id"), row
    )
    if change.readers:
        conn.execute(
            text("""
            INSERT INTO access_grants (org,user_id,resource_id) VALUES (:org,:reader,:id)
        """),
            [{**row, "reader": reader} for reader in change.readers],
        )
