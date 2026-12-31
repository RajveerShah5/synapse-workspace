"""Operation-specific policy for the single internal escalation workflow."""

import json
import re
from datetime import UTC
from hashlib import sha256
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text

from synapse.integrations import scope_lock

DESTINATION = "sandbox://northstar/platform/issues/1842"
EXPECTED = {
    "platform-1842": ("github", "platform/1842"),
    "acme-report": ("slack", "C201/341"),
}


def digest(run):
    payload = {
        key: run[key]
        for key in ("org", "requester", "revision", "destination", "body", "evidence")
    }
    return sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def render_comment(report, issue):
    """Only bounded fields from the allowed incident enter a proposed action."""
    message = report["body"]
    count = re.search(r"\b(two|three|four|[1-9]\d?) failed Salesforce syncs\b", message)
    threshold = re.search(r"past (\d{1,3}(?:,\d{3})*) records", message)

    def current(predicate):
        return {
            f["object"]
            for f in issue["assertions"]
            if f["predicate"] == predicate and not f["valid_to"]
        }

    if not (
        current("status") == {"Open"}
        and current("owned by") == {"Platform"}
        and current("assigned to") == {"Sarah Chen"}
    ):
        return None
    refs = {(f["predicate"], f["object"]) for f in report["assertions"]}
    if (
        not {("references", "#1842"), ("mentions customer", "Acme")} <= refs
        or not count
    ):
        return None
    day = report["occurred_at"].astimezone(UTC).strftime("%B %d").replace(" 0", " ")
    detail = f" just past {threshold[1]} records" if threshold else ""
    return (
        f"On {day}, Acme reported {count[1]} failed Salesforce syncs{detail}. "
        "We need to verify whether the retry issue explains these failures.\n\n"
        "Can Platform compare the original and retry session IDs for the affected jobs "
        "and check for expired token reuse? Please advise before we recommend a full sync."
    )


def proposal_context(conn):
    scope_lock(conn)
    if not conn.scalar(text("SELECT public.escalation_allowed()")):
        return None
    rows = (
        conn.execute(
            text("""
        SELECT DISTINCT ON (r.id) r.id,r.provider,r.external_id,v.revision,v.body,v.occurred_at,v.assertions
        FROM resources r JOIN resource_versions v ON (v.org,v.resource_id)=(r.org,r.id)
        WHERE r.id IN ('platform-1842','acme-report')
        ORDER BY r.id,v.revision DESC
    """)
        )
        .mappings()
        .all()
    )
    if {r["id"]: (r["provider"], r["external_id"]) for r in rows} != EXPECTED:
        return None
    data = {r["id"]: r for r in rows}
    comment = render_comment(data["acme-report"], data["platform-1842"])
    if not comment:
        return None
    return {r["id"]: r["revision"] for r in rows}, comment


def snapshot(conn):
    context = proposal_context(conn)
    return context[0] if context else None


def record(conn, run, action, actor):
    conn.execute(
        text("""
        INSERT INTO run_events(run_id,action,actor,revision,digest)
        VALUES(:id,:action,:actor,:revision,:digest)
    """),
        {**run, "action": action, "actor": actor},
    )


def create(conn, viewer, run_id: UUID, evidence: dict):
    context = proposal_context(conn)
    if not context:
        raise HTTPException(
            403, "Escalation is not permitted for this viewer or audience"
        )
    current, comment = context
    if evidence != current:
        raise HTTPException(409, "Evidence changed. Investigate again.")
    run = {
        "id": run_id,
        "org": viewer.org,
        "requester": viewer.user,
        "revision": 1,
        "body": comment,
        "destination": DESTINATION,
        "evidence": current,
    }
    result = (
        conn.execute(
            text("""
        INSERT INTO runs(id,org,requester,body,destination,evidence,digest,state)
        VALUES(:id,:org,:requester,:body,:destination,CAST(:evidence AS jsonb),:digest,'review')
        ON CONFLICT DO NOTHING RETURNING *
    """),
            {**run, "evidence": json.dumps(current), "digest": digest(run)},
        )
        .mappings()
        .first()
    )
    if result:
        record(conn, result, "proposed", viewer.user)
    else:
        prior = conn.scalar(
            text("SELECT evidence FROM runs WHERE id=:id"), {"id": run_id}
        )
        if prior != current:
            raise HTTPException(409, "Request key unavailable")


def decide(conn, viewer, run_id, decision):
    run = (
        conn.execute(text("SELECT * FROM runs WHERE id=:id FOR UPDATE"), {"id": run_id})
        .mappings()
        .first()
    )
    if not run:
        raise HTTPException(404, "Workflow not found")
    if decision.digest != run["digest"] or decision.revision != run["revision"]:
        raise HTTPException(409, "This revision has changed")
    if run["state"] not in ("review", "approved", "retry"):
        raise HTTPException(409, "This workflow is no longer editable")
    if decision.action in ("approve", "reject") and run["state"] != "review":
        raise HTTPException(409, "Already reviewed")
    updated = dict(run)
    if decision.action != "cancel" and (
        snapshot(conn) != run["evidence"] or run["digest"] != digest(run)
    ):
        raise HTTPException(409, "The evidence or authorization changed")
    if decision.action == "edit":
        if not decision.body or not decision.body.strip():
            raise HTTPException(422, "A comment is required")
        updated.update(body=decision.body.strip(), revision=run["revision"] + 1)
    elif decision.body is not None:
        raise HTTPException(422, "Edit and approve separately")
    updated["digest"] = digest(updated)
    updated["state"] = {
        "edit": "review",
        "approve": "approved",
        "reject": "rejected",
        "cancel": "cancelled",
    }[decision.action]
    updated["approved_digest"] = (
        updated["digest"] if decision.action == "approve" else None
    )
    conn.execute(
        text("""
        UPDATE runs SET body=:body,revision=:revision,state=:state,digest=:digest,
        approved_digest=:approved_digest,updated_at=now(),available_at=now(),reason=NULL
        WHERE id=:id
    """),
        updated,
    )
    record(
        conn,
        updated,
        updated["state"] if decision.action != "edit" else "edited",
        viewer.user,
    )


def list_runs(conn):
    current = snapshot(conn)
    runs = (
        conn.execute(
            text("""
        SELECT r.*,c.receipt,c.posted_at FROM runs r LEFT JOIN sandbox_comments c ON r.id=c.run_id
        ORDER BY r.created_at DESC LIMIT 100
    """)
        )
        .mappings()
        .all()
    )
    output = []
    for run in runs:
        item = {
            k: run[k]
            for k in ("id", "revision", "state", "created_at", "attempts", "updated_at")
        }
        if current == run["evidence"]:
            item.update(
                {
                    k: run[k]
                    for k in (
                        "digest",
                        "destination",
                        "evidence",
                        "body",
                        "reason",
                        "receipt",
                        "posted_at",
                    )
                }
            )
            item["history"] = (
                conn.execute(
                    text("""
                SELECT action,actor,revision,recorded_at FROM run_events WHERE run_id=:id ORDER BY id
            """),
                    {"id": run["id"]},
                )
                .mappings()
                .all()
            )
        else:
            item["reason"] = "Evidence changed or access expired"
        output.append(item)
    return output
