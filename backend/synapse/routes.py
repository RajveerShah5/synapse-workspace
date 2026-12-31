import json
import logging
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from synapse import workflows
from synapse.db import authorized
from synapse.models import GPT, Ollama, openai_enabled
from synapse.planner import execute, is_project_review
from synapse.planning import propose
from synapse.retrieval import Strategy, rank


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Context(Input):
    id: str = Field(min_length=1, max_length=200)
    revision: int = Field(ge=1)


class Question(Input):
    context: Context | None = None
    question: str = Field(min_length=3, max_length=600)
    local_model: bool = False
    chatgpt_model: str | None = Field(default=None, min_length=1, max_length=150)
    gpt: Literal["plan", "plan_and_select"] | None = None
    plan_with_model: bool = Field(default=False, strict=True)


class Search(Input):
    question: str = Field(min_length=2, max_length=600)
    strategy: Strategy = "graph"


class Proposal(Input):
    id: UUID
    evidence: dict[str, int] = Field(min_length=2, max_length=2)


class Decision(Input):
    action: Literal["edit", "approve", "cancel", "reject"]
    revision: int = Field(ge=1)
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    body: str | None = Field(default=None, max_length=2000)


def router(engine, coordinator, current):
    member = Depends(current)
    api = APIRouter(prefix="/api")

    @api.post("/search")
    def search(request: Search, viewer=member):
        with authorized(engine, viewer) as conn:
            return rank(conn, viewer.org, request.question, request.strategy)

    @api.get("/catalog")
    def catalog(q: str, viewer=member):
        if not 2 <= len(q.strip()) <= 120:
            raise HTTPException(422, "Enter 2 to 120 characters")
        with authorized(engine, viewer) as conn:
            conn.execute(text("SET LOCAL statement_timeout='4s'"))
            return [
                dict(r)
                for r in conn.execute(
                    text("""
                WITH candidates AS MATERIALIZED (
                    SELECT org,resource_id,revision FROM catalog_terms WHERE org=:org
                    AND lexeme=(SELECT term FROM unnest(tsvector_to_array(to_tsvector('english',:q))) term
                        ORDER BY length(term) DESC,term LIMIT 1)
                )
                SELECT r.id,r.provider,v.title,v.revision
                FROM candidates c JOIN resource_versions v USING(org,resource_id,revision) JOIN resources r ON (r.org,r.id)=(v.org,v.resource_id)
                WHERE v.org=:org AND v.terms @@ plainto_tsquery('english',:q)
                  AND NOT EXISTS (SELECT 1 FROM resource_versions newer
                    WHERE newer.org=v.org AND newer.resource_id=v.resource_id AND newer.revision>v.revision)
                ORDER BY v.occurred_at DESC, r.id LIMIT 20
            """),
                    {"org": viewer.org, "q": q},
                ).mappings()
            ]

    @api.get("/ai")
    def ai_options(viewer=member):
        return {"openai": openai_enabled(viewer)}

    @api.post("/investigate")
    def investigate_request(request: Question, http: Request, viewer=member):
        gpt = None
        if request.chatgpt_model is not None and not request.gpt:
            raise HTTPException(422, "Choose how to use ChatGPT.")
        if request.gpt:
            if request.local_model or request.plan_with_model:
                raise HTTPException(422, "Choose one AI provider.")
            if request.chatgpt_model is not None:
                gpt = http.app.state.chatgpt.access(http, request.chatgpt_model)
            elif not openai_enabled(viewer):
                raise HTTPException(403, "GPT is disabled for this member.")
            else:
                gpt = GPT()
        # Model routing only sees the question. Keep the DB connection free during inference.
        plan, report = (
            propose(request.question, gpt)
            if (gpt or request.plan_with_model)
            and not is_project_review(request.question, request.context)
            else (None, None)
        )
        if report and getattr(http.state, "binding", None) and current(http) != viewer:
            raise HTTPException(401, "Sign in to continue")
        selector = Ollama() if request.local_model else None
        if request.gpt == "plan_and_select" and report and report["mode"] == "openai":
            selector = gpt
        with authorized(engine, viewer) as conn:
            result = execute(
                conn,
                viewer,
                request.question,
                selector,
                request.context,
                plan,
            )
        if report:
            trace = result["trace"]
            trace["planning"] = report
            trace["total_ms"] = round(trace["total_ms"] + report["ms"], 2)
            if report["mode"] == "fallback":
                trace["steps"].insert(
                    0,
                    ("GPT" if gpt else "Local")
                    + " planning unavailable. Used built-in rules",
                )
            elif report["mode"] == "direct":
                trace["steps"].insert(0, "Used a direct lookup without model planning")
        if gpt:
            trace = result["trace"]
            if request.chatgpt_model:
                trace["chatgpt_plan"] = True
                if gpt.plan_error:
                    trace["chatgpt_error"] = gpt.plan_error
            trace["openai_attempts"] = gpt.attempts
            if gpt.attempts:
                trace["external_cost_usd"] = None
        # The selector may take seconds. Check for a revoked session as well as lost grants.
        if getattr(http.state, "binding", None) and current(http) != viewer:
            raise HTTPException(401, "Sign in to continue")
        with authorized(engine, viewer) as conn:
            versions = {
                r.id: r.revision
                for r in conn.execute(
                    text("""
                SELECT resource_id AS id,max(revision) AS revision FROM resource_versions
                WHERE org=:org AND resource_id=ANY(CAST(:ids AS text[])) GROUP BY resource_id
            """),
                    {"org": viewer.org, "ids": [r["id"] for r in result["sources"]]},
                )
            }
        if any(versions.get(r["id"]) != r["revision"] for r in result["sources"]):
            raise HTTPException(
                409, "Evidence changed during investigation. Please retry."
            )
        if result["can_draft"]:
            with authorized(coordinator, viewer) as conn:
                result["can_draft"] = bool(workflows.snapshot(conn))
        logging.getLogger("uvicorn.error").info(
            json.dumps(
                {
                    "event": "investigation",
                    "source_count": len(result["sources"]),
                    "step_count": len(result["trace"]["steps"]),
                    **{
                        key: value
                        for key, value in result["trace"].items()
                        if key != "steps"
                    },
                }
            )
        )
        return result

    @api.get("/workflows")
    def runs(viewer=member):
        with authorized(coordinator, viewer) as conn:
            return workflows.list_runs(conn)

    @api.post("/workflows", status_code=201)
    def draft(request: Proposal, x_synapse_action: str = Header(), viewer=member):
        if x_synapse_action != "review":
            raise HTTPException(403, "Expected review request")
        with authorized(coordinator, viewer) as conn:
            workflows.create(conn, viewer, request.id, request.evidence)
        return {"id": request.id}

    @api.post("/workflows/{run_id}")
    def decision(
        run_id: UUID,
        request: Decision,
        x_synapse_action: str = Header(),
        viewer=member,
    ):
        if x_synapse_action != "review":
            raise HTTPException(403, "Expected review request")
        with authorized(coordinator, viewer) as conn:
            workflows.decide(conn, viewer, run_id, request)
        return {"id": run_id}

    return api
