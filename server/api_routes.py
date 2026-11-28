"""API HTTP/WebSocket do servidor local (FastAPI). Autenticação por Bearer token."""
from __future__ import annotations

import ipaddress
import socket
from typing import Optional

from fastapi import FastAPI, Header, HTTPException, Request, WebSocket
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from server.authentication import AuthError
from server.websocket_manager import stream_metrics


class PairBody(BaseModel):
    code: str
    device_name: str = "Dispositivo"


class ActionBody(BaseModel):
    action: str


def _bearer(authorization: Optional[str]) -> Optional[str]:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None


def create_app(ctx, auth, remote) -> FastAPI:
    app = FastAPI(title="Smart PC Boost Local API", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def only_local_network(request: Request, call_next):
        host = request.client.host if request.client else ""
        try:
            ok = ipaddress.ip_address(host).is_private or ipaddress.ip_address(host).is_loopback
        except ValueError:
            ok = False
        if not ok:
            return JSONResponse({"error": "Somente rede local."}, status_code=403)
        return await call_next(request)

    @app.exception_handler(AuthError)
    async def auth_error(_, ex: AuthError):
        return JSONResponse({"error": str(ex)}, status_code=ex.status)

    def need(request: Request, authorization: Optional[str], scope: str) -> dict:
        return auth.authenticate(_bearer(authorization), scope, request.client.host if request.client else "")

    @app.get("/api/ping")
    async def ping():
        return {"app": "SmartPCBoost", "v": 1}

    @app.post("/api/pair")
    async def pair(body: PairBody, request: Request):
        ip = request.client.host if request.client else ""
        res = await run_in_threadpool(auth.pair, body.code, body.device_name, ip)  # pode aguardar o "Aprovar" no PC
        return {**res, "computer": socket.gethostname()}

    @app.get("/api/hardware")
    async def hardware(request: Request, authorization: Optional[str] = Header(None)):
        need(request, authorization, "monitor")
        snap = await run_in_threadpool(ctx.snapshot)
        analysis = ctx.engine.last_analysis
        return {"snapshot": snap, "profile": (analysis or {}).get("profile")}

    @app.get("/api/metrics")
    async def metrics(request: Request, authorization: Optional[str] = Header(None)):
        need(request, authorization, "monitor")
        return ctx.monitor.latest() or {}

    @app.get("/api/history")
    async def history(request: Request, seconds: int = 300, authorization: Optional[str] = Header(None)):
        need(request, authorization, "monitor")
        return {"samples": ctx.monitor.history(min(max(seconds, 1), 7200))}

    @app.get("/api/processes")
    async def processes(request: Request, authorization: Optional[str] = Header(None)):
        need(request, authorization, "monitor")
        rows = await run_in_threadpool(ctx.processes.sample)
        rows.sort(key=lambda r: (r["ram_mb"] or 0), reverse=True)
        return {"processes": rows[:80]}

    @app.get("/api/games")
    async def games(request: Request, authorization: Optional[str] = Header(None)):
        need(request, authorization, "monitor")
        active = ctx.games.active
        return {"running": await run_in_threadpool(ctx.games.running_games),
                "boost_active": bool(active), "active_name": active["name"] if active else None}

    @app.get("/api/alerts")
    async def alerts(request: Request, authorization: Optional[str] = Header(None)):
        need(request, authorization, "monitor")
        return {"alerts": ctx.alerts.log[-50:]}

    @app.post("/api/actions")
    async def actions(body: ActionBody, request: Request, authorization: Optional[str] = Header(None)):
        device = need(request, authorization, "control")
        return await run_in_threadpool(remote.run, device, body.action)  # bloqueia até o PC confirmar

    @app.websocket("/ws")
    async def ws(websocket: WebSocket, interval: float = 2.0):
        try:
            device = auth.authenticate(_bearer(websocket.headers.get("authorization")), "monitor",
                                       websocket.client.host if websocket.client else "")
        except AuthError:
            await websocket.close(code=4401)
            return
        await stream_metrics(websocket, ctx, auth, device, interval)

    return app
