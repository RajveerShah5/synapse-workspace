"""Poll a pinned synthetic sandbox with a dedicated read-only GitHub credential."""

import argparse
import json
import os
import sys
import time
from collections import Counter
from http.client import HTTPException

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from synapse.connectors.github import GitHub
from synapse.connectors.github_cli import FixtureCLI
from synapse.connectors.oauth import DeviceGrant, GrantError
from synapse.connectors.types import Change
from synapse.db import ingest_database
from synapse.ingestion import apply_change
from synapse.sync import ImportFailure

ORG = "github-lab"
OWNER = ("reviewer",)


def scope(conn):
    conn.execute(text("SELECT set_config('synapse.org',:org,true)"), {"org": ORG})


def reconcile(conn, source, inventory, attempt):
    """Compare a complete inventory, retaining revisions when access disappears."""
    rows = conn.execute(
        text("""
        SELECT DISTINCT ON (r.id) r.id,r.external_id,v.source_updated_at,v.author,v.title,v.body,
        EXISTS (SELECT 1 FROM access_grants g WHERE (g.org,g.resource_id)=(r.org,r.id)
                AND g.user_id='reviewer') AS visible
        FROM resources r JOIN resource_versions v ON (r.org,r.id)=(v.org,v.resource_id)
        WHERE r.org='github-lab' AND r.provider='github'
        ORDER BY r.id,v.revision DESC
    """)
    )
    previous = {row.external_id: row for row in rows}
    counts = Counter()
    now = conn.scalar(text("SELECT clock_timestamp()"))

    def apply(ext, op, issue=None, **fields):
        change = Change(
            event_id=f"{attempt}:{ext}:{op}",
            operation=op,
            changed_at=now,
            external_id=ext,
            **fields,
        )
        counts[
            apply_change(
                conn,
                ORG,
                "github",
                change,
                source_uri=f"https://github.com/{source.repo}/issues/{issue.number}"
                if issue
                else None,
                occurred_at=issue.created_at if issue else None,
                updated_at=issue.updated_at if issue else None,
            )
        ] += 1

    for number, issue in inventory.items():
        ext = f"{source.repo}/{number}"
        key = f"gh-{issue.id}"
        old = previous.pop(ext, None)
        content = issue.content()
        if not old:
            apply(
                ext,
                "create",
                issue,
                content=content,
                readers=OWNER,
                key=key,
                location=source.repo,
                case_name="Repository issues",
            )
            continue
        if key != old.id or issue.updated_at < old.source_updated_at:
            raise ValueError("Inconsistent issue identity or revision")
        if (old.author, old.title, old.body) != (
            content.author,
            content.title,
            content.body,
        ):
            apply(ext, "edit", issue, content=content)
        if not old.visible:
            apply(ext, "access", readers=OWNER)
    for ext, old in previous.items():
        if old.visible:
            apply(ext, "access", readers=())
    return dict(counts)


def poll(engine, source):
    binding = f"{source.repo_id}/{source.repo}"
    # Publish pending before network I/O. A superseded attempt cannot publish or mark failure.
    with engine.begin() as conn:
        scope(conn)
        attempt = conn.scalar(
            text("""
            INSERT INTO sync_state(org,provider,cursor_pos,prefix_hash,last_attempt_at)
            VALUES ('github-lab','github',1,:binding,clock_timestamp())
            ON CONFLICT (org,provider) DO UPDATE SET cursor_pos=sync_state.cursor_pos+1,
            prefix_hash=excluded.prefix_hash,status='pending',last_attempt_at=clock_timestamp(),error_code=NULL
            WHERE sync_state.prefix_hash=excluded.prefix_hash OR sync_state.last_success_at IS NULL RETURNING cursor_pos
        """),
            {"binding": binding},
        )
        if not attempt:
            raise ImportFailure("Sandbox already bound to another repository")
    try:
        inventory = source.inventory()
        with engine.begin() as conn:
            scope(conn)
            current = conn.scalar(
                text(
                    "SELECT cursor_pos FROM sync_state WHERE org='github-lab' AND provider='github' FOR UPDATE"
                )
            )
            if current != attempt:
                raise ImportFailure("Superseded inventory")
            counts = reconcile(conn, source, inventory, attempt)
            conn.execute(
                text("""UPDATE sync_state SET status='ready',last_success_at=clock_timestamp()
                WHERE org='github-lab' AND provider='github'""")
            )
            return counts
    except (
        OSError,
        HTTPException,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        SQLAlchemyError,
    ) as exc:
        with engine.begin() as conn:
            scope(conn)
            conn.execute(
                text("""UPDATE sync_state SET status='failed',error_code=:code
                WHERE org='github-lab' AND provider='github' AND cursor_pos=:attempt"""),
                {"attempt": attempt, "code": type(exc).__name__},
            )
        raise ImportFailure("Inventory failed. Lab evidence withheld.") from None


def pinned_fixture(engine):
    with engine.begin() as conn:
        scope(conn)
        binding = conn.scalar(
            text("""
            SELECT prefix_hash FROM sync_state WHERE org='github-lab' AND provider='github'
                AND last_success_at IS NOT NULL
        """)
        )
    if not binding:
        raise ValueError(
            "Set --synthetic-repo and --repo-id for the first fixture import"
        )
    repo_id, _, repo = binding.partition("/")
    return repo, int(repo_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synthetic-repo")
    parser.add_argument("--repo-id", type=int)
    credentials = parser.add_mutually_exclusive_group()
    credentials.add_argument(
        "--fixture-cli",
        action="store_true",
        help="Use the signed-in GitHub CLI for the dedicated synapse-fixture-lab only",
    )
    credentials.add_argument(
        "--oauth-client-id",
        help="GitHub App client ID with expiring device grants enabled",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Refresh the synthetic inventory every five minutes",
    )
    args = parser.parse_args()
    grant = None
    engine = ingest_database()
    try:
        if args.fixture_cli and args.synthetic_repo is None and args.repo_id is None:
            args.synthetic_repo, args.repo_id = pinned_fixture(engine)
        if not args.synthetic_repo or not args.repo_id:
            parser.error("Specify both --synthetic-repo and --repo-id")
        if args.oauth_client_id:
            if not sys.stderr.isatty():
                parser.error("Use an interactive terminal for device authorization")
            grant = DeviceGrant(args.oauth_client_id)
        source = (
            FixtureCLI(args.synthetic_repo, args.repo_id)
            if args.fixture_cli
            else GitHub(
                args.synthetic_repo,
                args.repo_id,
                grant.token if grant else os.getenv("SYNAPSE_LAB_TOKEN", ""),
            )
        )
        if grant:
            grant.authorize(
                lambda url, code: print(
                    f"Open {url} and enter {code} for your synthetic repository.",
                    file=sys.stderr,
                    flush=True,
                )
            )
        while True:
            print(json.dumps(poll(engine, source)), flush=True)
            if not args.watch:
                break
            time.sleep(300)
    except (ValueError, ImportFailure, GrantError) as exc:
        parser.error(str(exc))
    except KeyboardInterrupt:
        pass
    finally:
        if grant:
            grant.clear()
        engine.dispose()


if __name__ == "__main__":
    main()
