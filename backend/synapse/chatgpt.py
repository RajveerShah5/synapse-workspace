"""Sign in with ChatGPT for the single-process loopback launcher only."""

import base64
import json
import os
import secrets
from dataclasses import dataclass, field
from hashlib import sha256
from http.client import HTTPException as TransportError
from http.client import HTTPSConnection
from pathlib import Path
from threading import RLock
from time import time
from urllib.parse import urlencode
from uuid import uuid4

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse

from synapse.auth import token_hash
from synapse.models import GPT

ISSUER = "https://auth.openai.com"
RESOURCE = "https://api.openai.com/v1"
PERMISSION = "chatgpt.tokens.use.direct"
DYNAMIC = "dynamic_agent_client"
COOKIE = "synapse_oauth"
CALLBACK = "/auth/callback"
ERRORS = (OSError, TransportError, ValueError, TypeError, KeyError, jwt.PyJWTError)


def exchange(path, form=None, bearer=None):
    """Fixed destinations. Never follow redirects or relay provider errors."""
    client = HTTPSConnection(
        "api.openai.com" if bearer else "auth.openai.com", timeout=10
    )
    try:
        if bearer:
            client.request("GET", path, headers={"Authorization": "Bearer " + bearer})
        else:
            client.request(
                "POST",
                "/api/accounts/oauth/" + path,
                urlencode(form),
                {"Content-Type": "application/x-www-form-urlencoded"},
            )
        reply = client.getresponse()
        if reply.status != 200:
            raise ValueError("Provider rejected request")
        if path == "revoke":
            return
        raw = reply.read(2_097_153)
        if len(raw) > 2_097_152 or not isinstance(data := json.loads(raw), dict):
            raise ValueError("Invalid provider response")
        return data
    finally:
        client.close()


def save(path, data):
    temp = path.with_suffix(".tmp")
    with open(temp, "w", opener=lambda p, flags: os.open(p, flags, 0o600)) as f:
        json.dump(data, f)
    temp.replace(path)


@dataclass
class Grant:
    client: str
    refresh: str = ""
    access: str = ""
    expires: float = 0
    until: float = field(default_factory=lambda: time() + 28800)
    models: dict = field(default_factory=dict)

    def update(self, data):
        scope = data.get("scope", PERMISSION if self.refresh else "")
        if not isinstance(scope, str) or PERMISSION not in scope.split():
            raise PermissionError
        token, refresh = data["access_token"], data.get("refresh_token", self.refresh)
        if not all(isinstance(s, str) and s for s in (token, refresh)):
            raise ValueError
        self.refresh, self.access = refresh, token
        self.expires = time() + int(data["expires_in"])

    def token(self):
        if time() + 60 >= self.expires:
            self.update(
                exchange(
                    "token",
                    {
                        "client_id": self.client,
                        "grant_type": "refresh_token",
                        "refresh_token": self.refresh,
                        "resource": RESOURCE,
                    },
                )
            )
        return self.access

    def revoke(self):
        exchange(
            "revoke",
            {
                "token": self.refresh,
                "token_type_hint": "refresh_token",
                "client_id": self.client,
            },
        )


class ChatGPT:
    def __init__(self):
        directory = os.getenv("SYNAPSE_CHATGPT_DIR")
        self.root = Path(directory) if directory else None
        self.lock = RLock()
        self.pending = {}
        self.sessions = {}
        self.keys = jwt.PyJWKClient(ISSUER + "/.well-known/jwks.json", timeout=8)

    def available(self, request):
        return (
            self.root is not None
            and request.url.hostname == "127.0.0.1"
            and request.url.scheme == "http"
        )

    def begin(self, request, viewer, response):
        if not self.available(request):
            raise HTTPException(403, "Use the native Synapse server at 127.0.0.1.")
        with self.lock:
            self.root.mkdir(mode=0o700, exist_ok=True)
            host = self.root / "host.json"
            if not host.exists():
                save(host, uuid4().urn)
            profile = self.root / (
                sha256(json.dumps([viewer.org, viewer.user]).encode()).hexdigest()
                + ".json"
            )
            saved = json.loads(profile.read_text()) if profile.exists() else {}
            state, nonce, verifier, browser = [
                secrets.token_urlsafe(40) for _ in range(4)
            ]
            redirect = str(request.base_url).rstrip("/") + CALLBACK
            session = token_hash(request)
            self.pending = {
                k: v
                for k, v in self.pending.items()
                if v["expires"] > time() and v["session"] != session
            }
            self.pending[state] = {
                "expires": time() + 600,
                "nonce": nonce,
                "verifier": verifier,
                "browser": browser,
                "redirect": redirect,
                "session": session,
                "profile": profile,
                "saved": saved,
            }
            response.set_cookie(
                COOKIE,
                browser,
                max_age=600,
                path=CALLBACK,
                httponly=True,
                samesite="lax",
            )
            params = {
                "client_id": saved.get("client", DYNAMIC),
                "ext_agent_host_id": json.loads(host.read_text()),
                "redirect_uri": redirect,
                "response_type": "code",
                "scope": "openid profile email offline_access resource.invoke "
                + PERMISSION,
                "resource": RESOURCE,
                "state": state,
                "nonce": nonce,
                "code_challenge_method": "S256",
                "code_challenge": base64.urlsafe_b64encode(
                    sha256(verifier.encode()).digest()
                )
                .decode()
                .rstrip("="),
            }
            if not saved:
                params["agent_name_hint"] = "Synapse"
            return {"url": ISSUER + "/api/accounts/authorize?" + urlencode(params)}

    def complete(self, request):
        q = request.query_params
        with self.lock:
            state = q.get("state")
            p = self.pending.get(state)
            if (
                not p
                or p["expires"] <= time()
                or request.cookies.get(COOKIE) != p["browser"]
                or str(request.url).split("?")[0] != p["redirect"]
                or len(q.multi_items()) != len(q)
            ):
                return "invalid"
            del self.pending[state]
            if "error" in q:
                return "denied" if q["error"] == "access_denied" else "error"
            saved = p["saved"]
            client = q.get("client_id", saved.get("client"))
            if (
                not q.get("code")
                or not client
                or client == DYNAMIC
                or client != saved.get("client", client)
            ):
                return "invalid"
            profile = p["profile"]
            if profile.exists() and json.loads(profile.read_text()) != saved:
                return "invalid"
            if not saved:
                save(profile, {"client": client})
            data = exchange(
                "token",
                {
                    "client_id": client,
                    "code": q["code"],
                    "grant_type": "authorization_code",
                    "code_verifier": p["verifier"],
                    "redirect_uri": p["redirect"],
                    "resource": RESOURCE,
                },
            )
            token = data["id_token"]
            key = self.keys.get_signing_key_from_jwt(token)
            claims = jwt.decode(
                token,
                key.key,
                algorithms=["RS256"],
                issuer=ISSUER,
                audience=client,
                options={"require": ["exp", "sub", "nonce", "iss", "aud"]},
            )
            subject = sha256(claims["sub"].encode()).hexdigest()
            if (
                not claims["sub"]
                or claims["nonce"] != p["nonce"]
                or saved.get("subject", subject) != subject
            ):
                return "invalid"
            grant = Grant(client)
            grant.update(data)
            save(profile, {"client": client, "subject": subject})
            self.sessions[p["session"]] = grant
            return "connected" if "subject" in saved else "welcome"

    def active(self, request):
        with self.lock:
            self.sessions = {k: g for k, g in self.sessions.items() if g.until > time()}
            return (
                self.sessions.get(token_hash(request))
                if self.available(request)
                else None
            )

    def disconnect(self, request):
        session = token_hash(request)
        with self.lock:
            self.pending = {
                k: p for k, p in self.pending.items() if p["session"] != session
            }
            grant = self.sessions.pop(session, None)
        if grant:
            try:
                grant.revoke()
            except ERRORS:
                return False
        return True

    def access(self, request, model=None):
        with self.lock:
            grant = self.active(request)
            if not grant:
                raise HTTPException(403, "Connect your ChatGPT plan for this session.")
            if model is not None and model not in grant.models:
                raise HTTPException(422, "Choose an available ChatGPT model.")
            try:
                token = grant.token()
                if model is not None:
                    return GPT(plan_token=token, model=model)
                rows = exchange("/v1/models", bearer=token)["models"]
                grant.models = {
                    m["slug"]: m["display_name"]
                    for m in rows
                    if isinstance(m, dict)
                    and m.get("visibility") == "list"
                    and isinstance(m.get("slug"), str)
                    and isinstance(m.get("display_name"), str)
                }
                if not grant.models:
                    raise ValueError
                return grant.models
            except ERRORS:
                raise HTTPException(
                    502, "ChatGPT unavailable. Try again or disconnect and reconnect."
                ) from None

    def router(self, current):
        api = APIRouter()
        member = Depends(current)

        @api.get("/api/chatgpt")
        def status(request: Request, viewer=member):
            grant = self.active(request)
            return {
                "available": self.available(request),
                "connected": bool(grant),
                "models": grant.models if grant else {},
            }

        @api.post("/api/chatgpt/start")
        def start(request: Request, response: Response, viewer=member):
            return self.begin(request, viewer, response)

        @api.get(CALLBACK, include_in_schema=False)
        def callback(request: Request):
            try:
                result = self.complete(request)
            except PermissionError:
                result = "permission"
            except ERRORS:
                result = "error"
            response = RedirectResponse("/?chatgpt=" + result + "#investigate", 303)
            response.delete_cookie(COOKIE, path=CALLBACK, httponly=True, samesite="lax")
            return response

        @api.post("/api/chatgpt/models")
        def models(request: Request, viewer=member):
            return self.access(request)

        @api.post("/api/chatgpt/disconnect")
        def disconnect(request: Request, viewer=member):
            return {"revoked": self.disconnect(request)}

        return api
