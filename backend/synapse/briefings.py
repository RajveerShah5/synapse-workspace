"""Prepare a private agenda from the viewer's current, cited case records."""

import json
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from synapse.db import authorized
from synapse.knowledge import active


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    case_name: str = Field(min_length=1, max_length=250)
    revision: int = Field(ge=0)
    evidence: dict[str, int] = Field(min_length=1, max_length=100)
    selected: list[str] = Field(min_length=1, max_length=12)


RECORDS = text("""
    WITH latest AS (
        SELECT DISTINCT ON (r.id) r.id,r.provider,r.location,r.case_name,v.revision,
            v.author,v.title,v.body,v.assertions,v.source_updated_at
        FROM resources r JOIN resource_versions v ON (r.org,r.id)=(v.org,v.resource_id)
        WHERE r.org=:org
        ORDER BY r.id,v.revision DESC
    )
    SELECT * FROM latest ORDER BY source_updated_at DESC NULLS LAST,id
""")


def topic(row):
    facts = row.assertions
    owners = sorted(
        {
            f["object"]
            for f in facts
            if f["predicate"] in ("owned by", "assigned to") and active(f, None)
        }
    )
    statuses = sorted({f["object"] for f in facts if f["predicate"] == "status"})
    paragraphs = [p.strip() for p in row.body.split("\n\n") if p.strip()] or [row.body]
    if row.provider == "github":
        prompt = "Who will verify the next step, and when should we follow up?"
        if statuses and all(s.casefold() == "closed" for s in statuses):
            prompt = "What evidence confirms the resolution for the customer?"
        quote = paragraphs[-1]
    elif row.location == "#customer-support":
        prompt = "What is the customer impact, and what has changed since this report?"
        quote = paragraphs[0]
    elif row.location == "#release-notes":
        prompt = "Which cases does this change cover, and what remains unresolved?"
        quote = paragraphs[0]
    else:
        prompt = "What can we confirm from this update, and what is still uncertain?"
        quote = paragraphs[0]
    quote = quote[:480]
    return {
        "id": row.id,
        "revision": row.revision,
        "title": row.title,
        "provider": row.provider,
        "author": row.author,
        "updated_at": row.source_updated_at,
        "owners": owners,
        "statuses": statuses,
        "question": prompt,
        "quote": quote,
        "start": row.body.index(quote),
    }


def prepare(conn, viewer):
    grouped = defaultdict(list)
    for row in conn.execute(RECORDS, {"org": viewer.org}):
        grouped[row.case_name].append(row)
    saved = {r.case_name: r for r in conn.execute(text("SELECT * FROM meeting_plans"))}
    plans = []
    for case, rows in grouped.items():
        if len(rows) > 100:
            continue
        evidence = {r.id: r.revision for r in rows}
        prev = saved.get(case)
        valid = prev is not None and prev.evidence == evidence
        plans.append(
            {
                "case_name": case,
                "evidence": evidence,
                "topics": [topic(r) for r in rows],
                "revision": prev.revision if prev else 0,
                "selected": prev.selected if valid else list(evidence)[:5],
                "saved_at": prev.saved_at if valid else None,
                "stale": bool(prev and not valid),
            }
        )
    return plans


def save(conn, viewer, selection):
    actual = {
        r.id: r.revision
        for r in conn.execute(RECORDS, {"org": viewer.org})
        if r.case_name == selection.case_name
    }
    if actual != selection.evidence:
        raise HTTPException(
            409, "Evidence changed. Reload and review the current agenda."
        )
    if (
        len(set(selection.selected)) != len(selection.selected)
        or not set(selection.selected) <= actual.keys()
    ):
        raise HTTPException(422, "Choose distinct topics from the current case")
    params = {
        "org": viewer.org,
        "user": viewer.user,
        "case": selection.case_name,
        "revision": selection.revision,
        "evidence": json.dumps(actual),
        "selected": json.dumps(selection.selected),
    }
    if selection.revision == 0:
        sql = """INSERT INTO meeting_plans(org,requester,case_name,evidence,selected)
                VALUES (:org,:user,:case,CAST(:evidence AS jsonb),CAST(:selected AS jsonb))
                ON CONFLICT DO NOTHING RETURNING revision"""
    else:
        sql = """UPDATE meeting_plans SET revision=revision+1,saved_at=now(),
                evidence=CAST(:evidence AS jsonb),selected=CAST(:selected AS jsonb)
                WHERE revision=:revision AND case_name=:case RETURNING revision"""
    revision = conn.scalar(text(sql), params)
    if not revision:
        raise HTTPException(
            409, "Another tab changed this agenda. Reload to review it."
        )
    return {"revision": revision}


def briefing_router(coordinator, current):
    api = APIRouter(prefix="/api/briefs")
    member = Depends(current)

    @api.get("")
    def briefings(viewer=member):
        with authorized(coordinator, viewer) as conn:
            return prepare(conn, viewer)

    @api.post("")
    def save_brief(request: Selection, viewer=member):
        with authorized(coordinator, viewer) as conn:
            return save(conn, viewer, request)

    return api
