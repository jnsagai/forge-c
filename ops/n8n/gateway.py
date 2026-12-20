"""Authenticated, advisory-only HTTP surface for the two n8n workflows."""

import hmac
import json
import os
import re
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from .router import Policy, Router


def create_app(router: Router, token: str) -> FastAPI:
    if not re.fullmatch(r"[a-zA-Z0-9._~-]{32,256}", token):
        raise ValueError("configure a random FORGE_SUPERVISOR_TOKEN of at least 32 characters")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    expected = f"Bearer {token}".encode("ascii")

    @app.middleware("http")
    async def authorize(request: Request, call_next):
        auth = request.headers.getlist("authorization")
        if len(auth) != 1 or not hmac.compare_digest(auth[0].encode("latin1"), expected):
            return JSONResponse({"error": "unauthorized"}, 401, headers={"WWW-Authenticate": "Bearer"})
        if request.url.query:
            return JSONResponse({"error": "unexpected parameters"}, 400)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/v1/assessment")
    def assessment():
        return router.assess()

    @app.get("/v1/summary")
    def summary():
        return router.summary()

    @app.post("/v1/diagnose")
    async def diagnose(request: Request):
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            raise HTTPException(415, "expected application/json")
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > 256:
                raise HTTPException(413, "request too large")
            raw.extend(chunk)
        try:
            def single_id(fields):
                if len(fields) != 1 or fields[0][0] != "incident_id":
                    raise ValueError("expected incident_id")
                return dict(fields)

            incident = json.loads(raw, object_pairs_hook=single_id)["incident_id"]
            if not isinstance(incident, str) or not re.fullmatch(r"[0-9a-f]{24}", incident):
                raise ValueError("bad incident")
        except (ValueError, KeyError, TypeError):
            raise HTTPException(400, "expected only a valid incident_id") from None
        return await run_in_threadpool(router.diagnose, incident)

    return app


def from_environment() -> FastAPI:
    env = os.environ
    state = Path(env["FORGE_STATE_DIR"]) if env.get("FORGE_STATE_DIR") else Path(env["FORGE_DATA_ROOT"]) / "state"
    home = Path(env.get("FORGE_OBSERVER_HOME", "~/.local/state/forge-c-n8n")).expanduser().resolve()
    if home.is_relative_to(state.resolve()) or home.is_relative_to(Path(__file__).resolve().parents[2]):
        raise ValueError("use a private observer directory outside the checkout and factory state")
    policy = Policy.load(Path(env.get("FORGE_OBSERVER_POLICY", Path(__file__).with_name("policy.example.json"))))
    watch = None
    if env.get("FORGE_WATCH_CONFIG"):
        watch = Path(env["FORGE_WATCH_CONFIG"]), env["FORGE_WATCH_LINE"]
    router = Router(state / "supervisor/health.json", home / "observer.sqlite3", policy, watch)
    return create_app(router, env["FORGE_SUPERVISOR_TOKEN"])
