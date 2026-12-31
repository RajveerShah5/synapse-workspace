"""At-least-once job delivery. Only the synthetic tracker enforces our operation key."""

import json
import time
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from synapse.db import Viewer, authorized, workflow_database
from synapse.monitoring import heartbeat
from synapse.workflows import DESTINATION, digest, record, snapshot


def claim(engine):
    with engine.begin() as conn:
        run = (
            conn.execute(
                text("""
          UPDATE runs SET state='executing', attempts=attempts+1, lease=:lease,
             available_at=now()+interval '20 seconds', updated_at=now()
          WHERE id=(
             SELECT id FROM runs WHERE state IN ('approved','retry','executing') AND available_at<=now()
             ORDER BY available_at LIMIT 1 FOR UPDATE SKIP LOCKED
          ) RETURNING *
        """),
                {"lease": uuid4()},
            )
            .mappings()
            .first()
        )
        if run:
            record(conn, run, "claimed", "worker")
        return run


def dispatch(engine, job):
    with authorized(engine, Viewer(job["org"], job["requester"])) as conn:
        conn.execute(text("SET LOCAL statement_timeout='5s'"))
        run = (
            conn.execute(
                text("SELECT * FROM runs WHERE id=:id AND lease=:lease FOR UPDATE"), job
            )
            .mappings()
            .first()
        )
        if not run:
            return "lost"
        receipt = conn.scalar(
            text("SELECT digest FROM sandbox_comments WHERE run_id=:id"), job
        )
        if receipt:
            return "completed" if receipt == run["approved_digest"] else "failed"
        approved = conn.scalar(
            text("""
            SELECT EXISTS(SELECT FROM run_events WHERE run_id=:id AND action='approved'
              AND actor=:requester AND revision=:revision AND digest=:digest)
        """),
            run,
        )
        if (
            not approved
            or run["destination"] != DESTINATION
            or not (run["approved_digest"] == run["digest"] == digest(run))
        ):
            return "failed"
        if snapshot(conn) != run["evidence"]:
            return "stale"
        conn.execute(
            text("""
            INSERT INTO sandbox_comments(run_id,destination,body,digest)
            VALUES(:id,:destination,:body,:digest) ON CONFLICT(run_id) DO NOTHING
        """),
            run,
        )
        return "completed"


def finish(engine, job, state):
    if state == "lost":
        return
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL statement_timeout='5s'"))
        row = (
            conn.execute(
                text("SELECT * FROM runs WHERE id=:id AND lease=:lease FOR UPDATE"), job
            )
            .mappings()
            .first()
        )
        if not row:
            return
        if state == "retry":
            if conn.scalar(
                text(
                    "SELECT 1 FROM sandbox_comments WHERE run_id=:id AND digest=:digest"
                ),
                job,
            ):
                state = "completed"
            elif row["attempts"] >= 4:
                state = "failed"
        reason = {
            "failed": "Policy check failed or retries exhausted",
            "stale": "Evidence or access changed",
            "retry": "Temporary tracker failure",
        }.get(state)
        conn.execute(
            text("""
            UPDATE runs SET state=:state, reason=:reason, lease=NULL, updated_at=now(),
                available_at=now()+make_interval(secs=>:delay)
            WHERE id=:id
        """),
            {
                **row,
                "state": state,
                "reason": reason,
                "delay": 2 ** min(4, row["attempts"]),
            },
        )
        record(conn, row, state, "worker")
    print(
        json.dumps(
            {
                "event": "workflow",
                "id": str(job["id"]),
                "attempt": job["attempts"],
                "state": state,
            }
        ),
        flush=True,
    )


def tick(engine):
    job = claim(engine)
    if not job:
        return False
    try:
        state = dispatch(engine, job)
    except (SQLAlchemyError, TimeoutError):
        state = "retry"
    finish(engine, job, state)
    return True


def expire(engine):
    with engine.begin() as conn:
        conn.execute(text("SELECT public.expire_workspace_data()"))


if __name__ == "__main__":
    engine = workflow_database(worker=True)
    next_pulse = 0
    cleanup = 0
    while True:
        try:
            if time.monotonic() >= next_pulse:
                heartbeat(engine)
                next_pulse = time.monotonic() + 5
            if time.monotonic() >= cleanup:
                expire(engine)
                cleanup = time.monotonic() + 3600
            if not tick(engine):
                time.sleep(1)
        except SQLAlchemyError as exc:
            print(
                json.dumps(
                    {"event": "worker_database_error", "type": type(exc).__name__}
                ),
                flush=True,
            )
            time.sleep(5)
