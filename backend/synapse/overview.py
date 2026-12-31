"""Rebuild permission-scoped reports, reading lists and alerts from current evidence."""

import json
from collections import defaultdict
from hashlib import sha256
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from synapse.briefings import RECORDS
from synapse.db import authorized
from synapse.integrations import scope_lock
from synapse.knowledge import active

RULES = {
    "blocked": "Blocked work",
    "conflict": "Conflicting claims",
    "missing": "Unassigned work",
    "risk": "Unconfirmed cause",
    "handoff": "Ownership changes",
    "policy": "Different decisions",
}


def fingerprint(*fields):
    return sha256(
        json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["read", "acknowledge", "approve", "mute"]
    fingerprint: str = Field(pattern="^[a-f0-9]{64}$")
    version: int = Field(ge=0)
    enabled: bool


def signals(row, values):
    if any(len(values[k]) > 1 for k in ("owned by", "status", "decided")):
        yield (
            "conflict",
            "Compare the competing claims before choosing an owner or status.",
        )
    states = {v.casefold() for v in values["status"]}
    if states.intersection({"blocked", "on hold", "paused"}):
        yield (
            "blocked",
            "Confirm the blocking dependency and agree on a follow-up date.",
        )
    if (
        states.intersection({"open", "blocked", "in progress"})
        and not values["assigned to"]
    ):
        yield "missing", "Ask the responsible team to name an assignee."
    if any(f["kind"] == "uncertain" for f in row.assertions):
        yield (
            "risk",
            "Verify the cause against the original incident before reporting it.",
        )
    if any(f["predicate"] == "owned by" and f.get("valid_to") for f in row.assertions):
        yield "handoff", "Confirm the handoff with the current team."


def overview(conn, viewer):
    state = {
        (r.kind, r.fingerprint): r
        for r in conn.execute(
            text("""
        SELECT DISTINCT ON(kind,fingerprint) kind,fingerprint,enabled,id,occurred_at
        FROM review_events ORDER BY kind,fingerprint,id DESC
    """)
        )
    }
    valid = set()

    def control(kind, *fields):
        key = fingerprint(kind, *fields)
        valid.add((kind, key))
        last = state.get((kind, key))
        return {
            "kind": kind,
            "fingerprint": key,
            "version": last.id if last else 0,
            "enabled": last.enabled if last else False,
            "changed_at": last.occurred_at if last else None,
        }

    settings = {
        k: {"label": label, "control": control("mute", k)} for k, label in RULES.items()
    }
    role = conn.scalar(text("SELECT role FROM memberships"))
    groups = defaultdict(list)
    alerts = []
    for row in conn.execute(RECORDS, {"org": viewer.org}):
        values = defaultdict(set)
        for f in row.assertions:
            if active(f, None):
                values[f["predicate"]].add(f["object"])

        def names(key, values=values):
            return sorted(values[key])

        paragraphs = [p.strip() for p in row.body.split("\n\n") if p.strip()]
        quote = (paragraphs[-1] if paragraphs else row.body)[:360]
        entry = {
            "id": row.id,
            "title": row.title,
            "revision": row.revision,
            "provider": row.provider,
            "author": row.author,
            "updated": row.source_updated_at.isoformat()
            if row.source_updated_at
            else None,
            "teams": names("owned by"),
            "contacts": names("assigned to"),
            "statuses": names("status"),
            "dependencies": names("depends on"),
            "decisions": names("decided"),
            "quote": quote,
            "start": row.body.index(quote),
        }
        for rule, next_step in signals(row, values):
            if settings[rule]["control"]["enabled"]:
                continue
            alerts.append(
                {
                    "rule": rule,
                    "label": RULES[rule],
                    "title": row.title,
                    "source": row.id,
                    "revision": row.revision,
                    "next": next_step,
                    "case_name": row.case_name,
                    "control": control("acknowledge", rule, row.id, row.revision),
                }
            )
        groups[row.case_name].append(entry)
    projects = []
    for case, records in groups.items():
        summary = {
            "case_name": case,
            "sources": len(records),
            "blocked": sum(
                any(
                    s.lower() in {"blocked", "paused", "on hold"}
                    for s in entry["statuses"]
                )
                for entry in records
            ),
            "teams": sorted({name for entry in records for name in entry["teams"]}),
            "contacts": sorted(
                {name for entry in records for name in entry["contacts"]}
            ),
        }
        policies = [r for r in records if r["decisions"]]
        if (
            len(policies) > 1
            and len({d for r in policies for d in r["decisions"]}) > 1
            and not settings["policy"]["control"]["enabled"]
        ):
            first = policies[0]
            alerts.append(
                {
                    "rule": "policy",
                    "label": RULES["policy"],
                    "source": first["id"],
                    "revision": first["revision"],
                    "title": case + " · compare current decisions",
                    "next": "Review the different instructions in "
                    + ", ".join(r["title"] for r in policies)
                    + ".",
                    "case_name": case,
                    "control": control(
                        "acknowledge",
                        "policy",
                        [(r["id"], r["revision"]) for r in policies],
                    ),
                }
            )
        approval = control("approve", summary, records)
        for entry in records:
            entry["read"] = control("read", entry["id"], entry["revision"])
        projects.append({**summary, "approval": approval, "records": records})
    return (
        {"role": role, "projects": projects, "alerts": alerts, "settings": settings},
        valid,
        state,
    )


def overview_router(coordinator, current):
    member = Depends(current)
    api = APIRouter(prefix="/api/overview")

    @api.get("")
    def load(viewer=member):
        with authorized(coordinator, viewer) as conn:
            data, _, _ = overview(conn, viewer)
            return data

    @api.post("")
    def apply(review: Review, viewer=member):
        with authorized(coordinator, viewer) as conn:
            scope_lock(conn, exclusive=True)
            _, valid, state = overview(conn, viewer)
            key = (review.kind, review.fingerprint)
            if key not in valid:
                raise HTTPException(409, "Evidence changed. Reload to review it.")
            previous = state.get(key)
            if previous and previous.enabled == review.enabled:
                return {"version": previous.id}
            if (previous.id if previous else 0) != review.version:
                raise HTTPException(
                    409, "A newer review exists. Refresh before continuing."
                )
            version = conn.scalar(
                text("""
                INSERT INTO review_events(org,user_id,kind,fingerprint,enabled)
                VALUES (:org,:user,:kind,:fingerprint,:enabled) RETURNING id
            """),
                {**review.model_dump(), "org": viewer.org, "user": viewer.user},
            )
            return {"version": version}

    return api
