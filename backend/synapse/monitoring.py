"""Authenticated operational diagnostics. No document titles or request content."""

from fastapi import APIRouter, Depends
from sqlalchemy import text

from synapse.db import authorized


def heartbeat(engine):
    with engine.begin() as conn:
        conn.execute(text("UPDATE worker_heartbeat SET last_seen=clock_timestamp()"))


def monitor_router(coordinator, current):
    api = APIRouter()
    member = Depends(current)

    @api.get("/api/operations")
    def status(viewer=member):
        with authorized(coordinator, viewer) as conn:
            pulse = (
                conn.execute(
                    text("""
                SELECT last_seen>clock_timestamp()-interval '30 seconds' AS online,
                  NULLIF(last_seen,'epoch'::timestamptz) AS last_seen FROM worker_heartbeat
            """)
                )
                .mappings()
                .one()
            )
            counts = (
                conn.execute(
                    text("""
                SELECT count(*) FILTER (WHERE state IN ('approved','retry','executing')) AS pending,
                    count(*) FILTER (WHERE state IN ('stale','failed')) AS needs_review,
                    count(*) FILTER (WHERE state='executing' AND available_at<=now()) AS overdue,
                    count(*) FILTER (WHERE state='completed') AS completed
                FROM runs
            """)
                )
                .mappings()
                .one()
            )
            return {"worker": dict(pulse), "workflows": dict(counts)}

    return api
