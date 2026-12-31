"""Private saved prompts. Re-run on demand against fresh grants. Never store answers."""

import json
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from synapse.db import authorized
from synapse.integrations import scope_lock
from synapse.overview import fingerprint


class Saved(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    question: str = Field(min_length=3, max_length=600)
    sources: dict[str, int] = Field(min_length=1, max_length=40)
    topic: str | None = None


class Rating(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: Literal["helpful", "incorrect", "incomplete"] | None


def visible(conn, ids):
    return {
        r.resource_id: r.revision
        for r in conn.execute(
            text("""
    SELECT resource_id,max(revision) AS revision FROM resource_versions
    WHERE resource_id=ANY(CAST(:ids AS text[])) GROUP BY resource_id
    """),
            {"ids": list(ids)},
        )
    }


def history_router(engine, current):
    api = APIRouter(prefix="/api/history")
    member = Depends(current)

    @api.get("")
    def history(viewer=member):
        with authorized(engine, viewer) as conn:
            rows = (
                conn.execute(
                    text("""SELECT id,question,context,created_at,outcome FROM saved_questions
                 WHERE created_at>now()-interval '30 days' ORDER BY created_at DESC LIMIT 100""")
                )
                .mappings()
                .all()
            )
            versions = visible(
                conn, {k for row in rows for k in row.context["sources"]}
            )
            return [
                {key: value for key, value in row.items() if key != "context"}
                | {"topic": row.context["topic"]}
                for row in rows
                if all(versions.get(k) == v for k, v in row.context["sources"].items())
            ]

    @api.post("")
    def save(data: Saved, viewer=member):
        with authorized(engine, viewer) as conn:
            scope_lock(conn, exclusive=True)
            if visible(conn, data.sources) != data.sources or (
                data.topic and data.topic not in data.sources
            ):
                raise HTTPException(
                    409, "The evidence changed. Run the investigation again."
                )
            context = {"sources": data.sources, "topic": data.topic}
            params = {
                "org": viewer.org,
                "user": viewer.user,
                "question": data.question,
                "context": json.dumps(context),
                "snapshot": fingerprint(data.question, context),
                "id": uuid4(),
            }
            conn.execute(
                text(
                    "DELETE FROM saved_questions WHERE created_at<=now()-interval '30 days'"
                )
            )
            existing = conn.scalar(
                text("SELECT id FROM saved_questions WHERE snapshot=:snapshot"), params
            )
            if existing:
                return {"id": existing}
            conn.execute(
                text("""INSERT INTO saved_questions (id,org,user_id,question,context,snapshot)
                VALUES (:id,:org,:user,:question,CAST(:context AS jsonb),:snapshot)"""),
                params,
            )
            conn.execute(
                text("""DELETE FROM saved_questions WHERE id IN
                (SELECT id FROM saved_questions ORDER BY created_at DESC OFFSET 100)""")
            )
            return {"id": params["id"]}

    @api.post("/clear")
    def clear(viewer=member):
        with authorized(engine, viewer) as conn:
            scope_lock(conn, exclusive=True)
            conn.execute(text("DELETE FROM saved_questions"))
        return {"removed": True}

    @api.post("/{entry}")
    def rate(entry: UUID, data: Rating, viewer=member):
        with authorized(engine, viewer) as conn:
            scope_lock(conn, exclusive=True)
            context = conn.scalar(
                text(
                    "SELECT context FROM saved_questions WHERE id=:id AND created_at>now()-interval '30 days'"
                ),
                {"id": entry},
            )
            if not context or visible(conn, context["sources"]) != context["sources"]:
                raise HTTPException(404, "Saved question unavailable")
            conn.execute(
                text("UPDATE saved_questions SET outcome=:outcome WHERE id=:id"),
                {"outcome": data.outcome, "id": entry},
            )
        return data

    @api.post("/{entry}/remove")
    def remove(entry: UUID, viewer=member):
        with authorized(engine, viewer) as conn:
            conn.execute(
                text("DELETE FROM saved_questions WHERE id=:id"), {"id": entry}
            )
        return {"removed": True}

    return api
