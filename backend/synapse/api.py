import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from synapse.auth import identity, session_database, session_router
from synapse.briefings import briefing_router
from synapse.chatgpt import ChatGPT
from synapse.db import Viewer, authorized, database, workflow_database
from synapse.history import history_router
from synapse.integrations import Provider, sources_router
from synapse.knowledge import Fact
from synapse.monitoring import monitor_router
from synapse.overview import overview_router
from synapse.routes import router


class Profile(BaseModel):
    session: str | None
    organization: str
    display_name: str
    role: str


class Evidence(BaseModel):
    id: str
    provider: Provider
    external_id: str
    case_name: str
    source_uri: str
    location: str
    occurred_at: datetime
    source_updated_at: datetime
    author: str
    title: str
    revision: int
    body: str
    assertions: list[Fact]


LATEST = """
    SELECT DISTINCT ON (r.id) r.id, r.provider, r.case_name, r.external_id,
           r.location, r.source_uri, v.revision, v.occurred_at,
           coalesce(v.source_updated_at, v.occurred_at) AS source_updated_at, v.author, v.title, v.body, v.assertions
    FROM resources r JOIN resource_versions v ON (r.org,r.id) = (v.org,v.resource_id)
    WHERE r.org = :org
"""


def create_app() -> FastAPI:
    auth = session_database()
    current = identity(auth)
    member = Depends(current)
    engine = database()
    coordinator = workflow_database()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        with engine.connect() as conn:
            if not conn.scalar(
                text("""
                SELECT rolname = 'synapse_reader' AND NOT rolsuper AND NOT rolbypassrls
                FROM pg_roles WHERE rolname = current_user
            """)
            ):
                raise RuntimeError("Expected a restricted database reader")
        try:
            yield
        finally:
            engine.dispose()
            coordinator.dispose()
            auth.dispose()

    app = FastAPI(title="Synapse · Synthetic evidence", lifespan=lifespan)
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
    )

    @app.middleware("http")
    async def private_responses(request: Request, call_next):
        started = perf_counter()
        request_id = uuid4().hex
        if request.method == "POST" and (
            not request.headers.get("content-length", "").isdigit()
            or len(request.headers["content-length"]) > 8
            or int(request.headers["content-length"]) > 65536
        ):
            response = JSONResponse(
                {"detail": "Send a JSON request of at most 64 KiB"}, status_code=413
            )
        else:
            response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api/"):
            logging.getLogger("uvicorn.error").info(
                json.dumps(
                    {
                        "event": "api",
                        "request": request_id,
                        "status": response.status_code,
                        "route": getattr(request.scope.get("route"), "path", "unknown"),
                        "ms": round((perf_counter() - started) * 1000, 2),
                    }
                )
            )
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.exception_handler(SQLAlchemyError)
    async def unavailable(request: Request, exc: SQLAlchemyError):
        logging.getLogger("uvicorn.error").error(
            "database_error type=%s", type(exc).__name__
        )
        return JSONResponse({"detail": "Evidence store unavailable"}, status_code=503)

    @app.get("/api/me")
    def profile(request: Request, viewer: Viewer = member) -> Profile:
        with authorized(engine, viewer) as conn:
            row = (
                conn.execute(
                    text("""
                SELECT o.name AS organization, m.display_name, m.role
                FROM organizations o JOIN memberships m ON o.id = m.org
            """)
                )
                .mappings()
                .one_or_none()
            )
            if not row:
                raise HTTPException(403, "No active membership")
            return Profile(**row, session=getattr(request.state, "binding", None))

    @app.get("/api/evidence")
    def evidence(viewer: Viewer = member) -> list[Evidence]:
        """Small synthetic snapshot, limited to the current viewer."""
        with authorized(engine, viewer) as conn:
            rows = conn.execute(
                text(f"""
                SELECT * FROM ({LATEST} ORDER BY r.id, v.revision DESC) current_versions
                ORDER BY occurred_at DESC, id
            """),
                {"org": viewer.org},
            )
            return [Evidence(**row) for row in rows.mappings()]

    @app.get("/api/evidence/{resource_id}")
    def detail(resource_id: str, viewer: Viewer = member) -> Evidence:
        with authorized(engine, viewer) as conn:
            row = (
                conn.execute(
                    text(
                        LATEST
                        + """
                AND r.id = :id ORDER BY r.id, v.revision DESC
            """
                    ),
                    {"org": viewer.org, "id": resource_id},
                )
                .mappings()
                .one_or_none()
            )
            if not row:
                raise HTTPException(404, "Evidence not found")
            return Evidence(**row)

    app.state.current_member = current
    app.state.chatgpt = ChatGPT()
    app.include_router(app.state.chatgpt.router(current))
    app.include_router(session_router(auth))
    app.include_router(history_router(coordinator, current))
    app.include_router(overview_router(coordinator, current))
    app.include_router(monitor_router(coordinator, current))
    app.include_router(sources_router(engine, coordinator, current))
    app.include_router(router(engine, coordinator, current))
    app.include_router(briefing_router(coordinator, current))
    dist = Path(__file__).resolve().parents[2] / "frontend/dist"
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True))
    return app
