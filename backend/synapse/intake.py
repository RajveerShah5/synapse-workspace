"""Single-reviewer connector sandbox with full-inventory grant reconciliation."""

import argparse
import json
import os
import re
import time
from contextlib import nullcontext
from hashlib import sha256
from http.client import HTTPException
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from synapse.connectors.online import drive, drive_document, slack
from synapse.connectors.types import Change
from synapse.db import ingest_database
from synapse.ingestion import apply_change
from synapse.slack_events import Events, listen
from synapse.sync import ImportFailure


def reconcile(conn, provider, attempt, documents):
    previous = {
        r.external_id: r
        for r in conn.execute(
            text("""
       SELECT DISTINCT ON (r.id) r.id,r.external_id,v.source_updated_at,v.title,v.body,
       EXISTS(SELECT FROM access_grants g WHERE (g.org,g.resource_id)=(r.org,r.id) AND g.user_id='reviewer') AS visible
       FROM resources r JOIN resource_versions v ON (r.org,r.id)=(v.org,v.resource_id)
       WHERE r.org='intake' AND r.provider=:provider ORDER BY r.id,v.revision DESC
    """),
            {"provider": provider},
        )
    }
    changes = []
    now = conn.scalar(text("SELECT clock_timestamp()"))

    def apply(external, action, doc=None, **fields):
        change = Change(
            event_id=f"{attempt}/{action}/{external}",
            external_id=external,
            operation=action,
            changed_at=now,
            **fields,
        )
        changes.append(
            apply_change(
                conn,
                "intake",
                provider,
                change,
                source_uri=doc.uri if doc else None,
                occurred_at=doc.updated if doc else None,
                updated_at=doc.updated if doc else None,
            )
        )

    if len({doc.id for doc in documents}) != len(documents):
        raise ValueError("Unstable page boundary")
    for doc in documents:
        old = previous.pop(doc.id, None)
        if not old:
            apply(
                doc.id,
                "create",
                doc,
                content=doc.content,
                key=provider + "-" + sha256(doc.id.encode()).hexdigest()[:32],
                location="Connector lab",
                case_name="Atlas renewals",
                readers=("reviewer",),
            )
        else:
            if old.source_updated_at > doc.updated:
                raise ValueError("Old document")
            if (old.title, old.body) != (doc.content.title, doc.content.body):
                apply(doc.id, "edit", doc, content=doc.content)
            if not old.visible:
                apply(doc.id, "access", readers=("reviewer",))
    for external, row in previous.items():
        if row.visible:
            apply(external, "access", readers=())
    return {"records": len(documents), "changes": len(changes)}


def refresh(engine, provider, binding, fetch):
    if provider not in ("slack", "drive") or not re.fullmatch(
        r"[A-Za-z0-9_-]{6,200}", binding
    ):
        raise ValueError("Check the source ID")
    params = {"provider": provider, "binding": binding}

    def scope(conn):
        conn.execute(text("SELECT set_config('synapse.org','intake',true)"))

    with engine.begin() as conn:
        scope(conn)
        attempt = conn.scalar(
            text("""
        INSERT INTO sync_state(org,provider,cursor_pos,prefix_hash,last_attempt_at)
        VALUES('intake',:provider,1,:binding,clock_timestamp()) ON CONFLICT(org,provider)
        DO UPDATE SET status='pending',cursor_pos=sync_state.cursor_pos+1,last_attempt_at=clock_timestamp(),
        prefix_hash=:binding,error_code=NULL WHERE sync_state.prefix_hash=:binding OR sync_state.last_success_at IS NULL
        RETURNING cursor_pos"""),
            params,
        )
        if not attempt:
            raise ImportFailure("Different source already pinned")
    params["attempt"] = attempt
    try:
        docs = fetch()
        with engine.begin() as conn:
            scope(conn)
            if (
                conn.scalar(
                    text(
                        "SELECT cursor_pos FROM sync_state WHERE org='intake' AND provider=:provider FOR UPDATE"
                    ),
                    params,
                )
                != attempt
            ):
                raise ImportFailure("Superseded poll")
            report = reconcile(conn, provider, attempt, docs)
            conn.execute(
                text(
                    "UPDATE sync_state SET status='ready',last_success_at=clock_timestamp() WHERE org='intake' AND provider=:provider"
                ),
                params,
            )
            return report
    except (
        HTTPException,
        SQLAlchemyError,
        ValueError,
        OSError,
        TypeError,
        KeyError,
        AttributeError,
        OverflowError,
        IndexError,
        ImportFailure,
    ) as exc:
        with engine.begin() as conn:
            scope(conn)
            conn.execute(
                text("""UPDATE sync_state SET status='failed',error_code=:code WHERE org='intake' AND provider=:provider
                              AND cursor_pos=:attempt"""),
                {**params, "code": type(exc).__name__},
            )
        raise ImportFailure("Refresh failed. Evidence withheld.") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", choices=["drive", "slack"])
    parser.add_argument("--source-id", required=True)
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--watch", action="store_true")
    parser.add_argument(
        "--events-port",
        type=int,
        help="Optional Slack Events loopback listener for --watch",
    )
    args = parser.parse_args()
    if args.events_port is not None and (
        args.source != "slack"
        or not args.watch
        or not 1024 <= args.events_port <= 65535
    ):
        parser.error("Events require Slack watch mode and a nonprivileged port")
    if args.snapshot and (args.watch or args.source != "drive"):
        parser.error("Snapshots support one Drive import only")

    def fetch():
        if args.snapshot:
            if args.snapshot.stat().st_size > 131072:
                raise ValueError("Oversized capture")
            data = json.loads(args.snapshot.read_bytes())
            return drive_document(args.source_id, data, data["content"])
        return (drive if args.source == "drive" else slack)(
            args.source_id, os.environ.get("SYNAPSE_SOURCE_TOKEN", "")
        )

    engine = ingest_database()
    try:
        events = (
            Events(args.source_id, os.getenv("SYNAPSE_SLACK_SIGNING_SECRET", ""))
            if args.events_port
            else None
        )
        with listen(events, args.events_port) if events else nullcontext():
            while True:
                if events:
                    events.wake.clear()
                print(
                    json.dumps(refresh(engine, args.source, args.source_id, fetch)),
                    flush=True,
                )
                if not args.watch:
                    break
                if events:
                    # Coalesce event bursts and respect the slowest history polling tier.
                    time.sleep(60)
                    events.wake.wait(timeout=240)
                else:
                    time.sleep(300)
    except (ImportFailure, ValueError) as exc:
        parser.error(str(exc))
    except KeyboardInterrupt:
        pass
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
