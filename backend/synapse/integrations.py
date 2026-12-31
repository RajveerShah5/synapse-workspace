"""Source health and per-member exclusions. Upstream credentials stay with ingestion."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text

from synapse.db import authorized

Provider = Literal[
    "github", "slack", "drive", "gmail", "calendar", "jira", "notion", "ledger"
]


class Health(BaseModel):
    provider: Provider
    status: Literal["pending", "ready", "partial", "failed"]
    last_success_at: datetime | None
    last_attempt_at: datetime | None
    included: bool
    mode: Literal["recording", "repository", "sandbox"]
    expired: bool


class Preference(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    included: bool


def scope_lock(conn, *, exclusive=False):
    """Order a personal scope change against dispatch, without locking other users."""
    function = "pg_advisory_xact_lock" if exclusive else "pg_advisory_xact_lock_shared"
    conn.execute(
        text(f"""
        SELECT {function}(hashtext(current_setting('synapse.org')), hashtext(current_setting('synapse.viewer')))
    """)
    )


def sources_router(engine, coordinator, current):
    member = Depends(current)
    api = APIRouter(prefix="/api/sources")

    @api.get("")
    def sources(viewer=member) -> list[Health]:
        with authorized(engine, viewer) as conn:
            rows = conn.execute(
                text("""
                WITH states AS (
                    SELECT s.provider,s.status,s.last_attempt_at,s.last_success_at,
                        e.provider IS NULL AS included,
                        CASE WHEN s.org='github-lab' THEN 'repository' WHEN s.org='intake' THEN 'sandbox' ELSE 'recording' END AS mode,
                        s.org IN ('github-lab','intake') AND s.status='ready' AND
                        coalesce(s.last_success_at<=statement_timestamp()-interval '15 minutes',true) AS expired
                    FROM sync_state s LEFT JOIN excluded_sources e
                      ON (s.org,s.provider)=(e.org,e.provider)
                    WHERE s.org=:org
                )
                SELECT provider,CASE WHEN expired THEN 'failed' ELSE status END AS status,
                    last_success_at,last_attempt_at,included,mode,expired
                FROM states ORDER BY provider
            """),
                {"org": viewer.org},
            )
            return [Health(**row) for row in rows.mappings()]

    @api.post("/{provider}")
    def change(provider: Provider, preference: Preference, viewer=member):
        params = {"org": viewer.org, "user": viewer.user, "provider": provider}
        with authorized(coordinator, viewer) as conn:
            scope_lock(conn, exclusive=True)
            if not conn.scalar(
                text("SELECT 1 FROM sync_state WHERE org=:org AND provider=:provider"),
                params,
            ):
                raise HTTPException(404, "Source unavailable")
            if preference.included:
                conn.execute(
                    text(
                        "DELETE FROM excluded_sources WHERE org=:org AND user_id=:user AND provider=:provider"
                    ),
                    params,
                )
            else:
                conn.execute(
                    text(
                        "INSERT INTO excluded_sources VALUES (:org,:user,:provider) ON CONFLICT DO NOTHING"
                    ),
                    params,
                )
        return preference

    return api
