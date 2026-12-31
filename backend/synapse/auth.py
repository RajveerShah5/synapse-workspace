"""Local machine-generated keys for synthetic members. No human passwords."""

import os
import re
import secrets
from collections import deque
from hashlib import sha256
from threading import Lock
from time import monotonic

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import URL, create_engine, text

from synapse.db import Viewer

COOKIE = "synapse_session"
KEY = re.compile(r"[0-9a-f]{64}")


def digest(value: str) -> bytes:
    return sha256(value.encode()).digest()


def provision(conn, viewer: Viewer, key: str, *, rotate=False):
    if not KEY.fullmatch(key):
        raise ValueError("Expected a generated 32-byte key")
    params = {"org": viewer.org, "user": viewer.user, "digest": digest(key)}
    if rotate:
        conn.execute(
            text("DELETE FROM access_keys WHERE org=:org AND user_id=:user"), params
        )
    conn.execute(
        text("""
        INSERT INTO access_keys VALUES (:org,:user,:digest)
        ON CONFLICT (org,user_id) DO NOTHING
    """),
        params,
    )
    if not conn.scalar(
        text("""
        SELECT 1 FROM access_keys WHERE org=:org AND user_id=:user AND digest=:digest
    """),
        params,
    ):
        raise ValueError("Key mismatch. Rotate this member's access key explicitly.")


def session_database():
    return create_engine(
        URL.create(
            "postgresql+psycopg",
            username="synapse_auth",
            password=os.environ["AUTH_PASSWORD"],
            host=os.environ["SYNAPSE_DB_HOST"],
            database=os.environ["SYNAPSE_DB_NAME"],
        ),
        pool_pre_ping=True,
        hide_parameters=True,
    )


def token_hash(request: Request):
    return digest(request.cookies.get(COOKIE, ""))


def require_same_origin(request: Request):
    origin = request.headers.get("origin")
    if request.headers.get("x-synapse-action") != "review" or (
        origin and origin != str(request.base_url).rstrip("/")
    ):
        raise HTTPException(403, "Expected a same-origin request")


def identity(engine):
    def current(request: Request):
        if request.method != "GET":
            require_same_origin(request)
        with engine.connect() as conn:
            row = conn.execute(
                text("""
                SELECT k.org,k.user_id,s.binding FROM browser_sessions s
                JOIN access_keys k ON k.digest=s.credential
                WHERE s.token_hash=:token AND s.expires_at>clock_timestamp()
            """),
                {"token": token_hash(request)},
            ).one_or_none()
        if not row:
            raise HTTPException(401, "Sign in to continue")
        binding = str(row.binding)
        if (
            request.url.path != "/api/me"
            and request.headers.get("x-synapse-session") != binding
        ):
            raise HTTPException(401, "Refresh this workspace")
        request.state.binding = binding
        return Viewer(row.org, row.user_id)

    return current


def session_router(engine):
    api = APIRouter(prefix="/api/session")

    # One loopback deployment, with no proxy headers or external rate-limit service.
    attempts = deque()
    lock = Lock()

    @api.post("/login")
    def login(request: Request, response: Response, payload: dict):
        require_same_origin(request)
        with lock:
            now = monotonic()
            while attempts and attempts[0] <= now - 60:
                attempts.popleft()
            if len(attempts) >= 30:
                raise HTTPException(
                    429,
                    "Too many attempts. Try again in a minute.",
                    headers={"Retry-After": "60"},
                )
            attempts.append(now)
        key = payload.get("key")
        if not isinstance(key, str) or not KEY.fullmatch(key) or len(payload) != 1:
            raise HTTPException(401, "Invalid access key")
        token = secrets.token_hex(32)
        with engine.begin() as conn:
            conn.execute(
                text(
                    "DELETE FROM browser_sessions WHERE expires_at<=now() OR token_hash=:old"
                ),
                {"old": token_hash(request)},
            )
            if not conn.scalar(
                text("""
                INSERT INTO browser_sessions(token_hash,credential)
                SELECT :token,digest FROM access_keys WHERE digest=:key
                RETURNING true
            """),
                {"token": digest(token), "key": digest(key)},
            ):
                raise HTTPException(401, "Invalid access key")
        response.set_cookie(
            COOKIE,
            token,
            max_age=28800,
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
            path="/api",
        )
        return {"ok": True}

    @api.post("/logout")
    def logout(request: Request, response: Response):
        require_same_origin(request)
        with engine.begin() as conn:
            conn.execute(
                text("DELETE FROM browser_sessions WHERE token_hash=:token"),
                {"token": token_hash(request)},
            )
        request.app.state.chatgpt.disconnect(request)
        response.delete_cookie(COOKIE, path="/api", httponly=True, samesite="strict")
        return {"ok": True}

    return api
