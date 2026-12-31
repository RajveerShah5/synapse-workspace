"""Checkpoint one page at a time. No source writes or user-controlled input."""

import argparse
import json
from collections import Counter
from dataclasses import asdict, dataclass, replace

from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from synapse.connectors.fixtures import recordings
from synapse.connectors.types import Connector, Cursor
from synapse.db import ingest_database
from synapse.ingestion import apply_change


class ImportFailure(Exception):
    """Safe to display without logging raw provider data."""


@dataclass(frozen=True)
class Report:
    org: str
    provider: str
    cursor: int
    status: str
    results: dict[str, int]


def sync_page(
    engine: Engine, source: Connector, limit: int, *, initial_end: int | None = None
) -> Report:
    if limit < 1:
        raise ValueError("Page size must be positive")
    key = {"org": source.org, "provider": source.provider}
    error = None
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('synapse.org',:org,true)"), key)
        conn.execute(
            text("""
            INSERT INTO sync_state (org,provider) VALUES (:org,:provider)
            ON CONFLICT DO NOTHING
        """),
            key,
        )
        state = conn.execute(
            text("""
            SELECT cursor_pos,prefix_hash,status FROM sync_state
            WHERE org=:org AND provider=:provider FOR UPDATE
        """),
            key,
        ).one()
        cursor = Cursor(state.cursor_pos, state.prefix_hash)
        if initial_end is not None and cursor.position >= initial_end:
            return Report(
                **key, cursor=cursor.position, status="initialized", results={}
            )
        try:
            with conn.begin_nested():
                page = source.page(cursor, limit)
                counts = Counter(
                    apply_change(conn, source.org, source.provider, c)
                    for c in page.changes
                )
                status = "partial" if page.more else "ready"
                conn.execute(
                    text("""
                    UPDATE sync_state SET cursor_pos=:position,prefix_hash=:prefix_hash,
                        last_attempt_at=clock_timestamp(),last_success_at=clock_timestamp(),
                        error_code=NULL,status=:status
                    WHERE org=:org AND provider=:provider
                """),
                    {**key, **asdict(page.end), "status": status},
                )
        except (
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            OSError,
            SQLAlchemyError,
        ) as exc:
            # Roll back all page data first, then commit only a redacted failure.
            error = type(exc).__name__
            conn.execute(
                text("""
                UPDATE sync_state SET status='failed',last_attempt_at=clock_timestamp(),error_code=:error
                WHERE org=:org AND provider=:provider
            """),
                {**key, "error": error},
            )
    if error:
        raise ImportFailure(
            f"{source.org}/{source.provider} at offset {cursor.position}: {error}"
        )
    return Report(**key, cursor=page.end.position, status=status, results=dict(counts))


def initial_import() -> None:
    engine = ingest_database()
    try:
        for feed in recordings():
            end = len(feed.history.read_bytes().splitlines())
            history = replace(feed, updates=None)
            while sync_page(engine, history, 3, initial_end=end).status == "partial":
                pass
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--org")
    parser.add_argument(
        "--provider", choices=sorted({s.provider for s in recordings()})
    )
    parser.add_argument("--page-size", type=int, default=3)
    parser.add_argument("--one-page", action="store_true")
    args = parser.parse_args()
    sources = [
        s
        for s in recordings()
        if (not args.org or s.org == args.org)
        and (not args.provider or s.provider == args.provider)
    ]
    if not sources or args.page_size < 1:
        parser.error("Expected an existing recording and a positive page size")
    engine = ingest_database()
    failed = False
    for source in sources:
        try:
            while True:
                report = sync_page(engine, source, args.page_size)
                print(json.dumps(asdict(report)), flush=True)
                if args.one_page or report.status != "partial":
                    break
        except ImportFailure as exc:
            print(json.dumps({"status": "failed", "error": str(exc)}), flush=True)
            failed = True
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
