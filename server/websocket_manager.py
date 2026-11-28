"""Stream de métricas via WebSocket. Lê `monitor.latest()` (leitura compartilhada,
sem novas leituras de hardware). Intervalo 1–3 s; fecha se o acesso for revogado."""
from __future__ import annotations

import asyncio
import json

MIN_INTERVAL, MAX_INTERVAL = 1.0, 3.0


def clamp_interval(v) -> float:
    try:
        return min(MAX_INTERVAL, max(MIN_INTERVAL, float(v)))
    except (TypeError, ValueError):
        return 2.0


async def stream_metrics(ws, ctx, auth, device: dict, interval: float) -> None:
    from starlette.websockets import WebSocketDisconnect
    await ws.accept()
    interval, last_ts = clamp_interval(interval), None
    try:
        await ws.send_text(json.dumps({"type": "hello", "computer": _pc_name(), "interval": interval,
                                       "permissions": {"monitor": bool(device["perm_monitor"]),
                                                       "control": bool(device["perm_control"])}}))
        while True:
            if not auth.still_valid(device["id"]):
                await ws.close(code=4403)
                return
            sample = ctx.monitor.latest()
            if sample and sample["ts"] != last_ts:
                last_ts = sample["ts"]
                await ws.send_text(json.dumps({"type": "metrics", "data": sample}))
            try:
                msg = await asyncio.wait_for(ws.receive_text(), timeout=interval)
                data = json.loads(msg)
                if data.get("type") == "set_interval":
                    interval = clamp_interval(data.get("seconds"))
                elif data.get("type") == "ping":
                    await ws.send_text(json.dumps({"type": "pong"}))
            except asyncio.TimeoutError:
                pass
            except json.JSONDecodeError:
                pass
    except WebSocketDisconnect:
        return


def _pc_name() -> str:
    import socket
    return socket.gethostname()
