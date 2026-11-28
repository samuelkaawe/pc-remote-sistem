"""Ciclo de vida do servidor local (TLS) e dados de pareamento (QR Code)."""
from __future__ import annotations

import io
import json
import os
import socket
import threading
import time
from typing import Optional

from server.authentication import AuthService
from server.device_manager import DeviceManager
from server.remote_actions import RemoteController
from server.tls import ensure_cert


def local_ip() -> Optional[str]:
    """IP da interface de rede local (o socket UDP não envia pacote algum)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


class LocalServer:
    def __init__(self, ctx, port: int = 8765, approve_cb=None, confirm_cb=None):
        self.ctx, self.port = ctx, port
        self.devices = DeviceManager(os.path.join(ctx.dir, "devices.db"))
        self.auth = AuthService(self.devices, approve_cb=approve_cb)
        self.remote = RemoteController(ctx, confirm_cb=confirm_cb)
        self._server = None
        self._thread: Optional[threading.Thread] = None
        self.fingerprint: Optional[str] = None
        self.error: Optional[str] = None

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and self._server and self._server.started)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        import uvicorn
        from server.api_routes import create_app
        ip = local_ip()
        cert, key, self.fingerprint = ensure_cert(os.path.join(self.ctx.dir, "tls"), [ip] if ip else [])
        config = uvicorn.Config(create_app(self.ctx, self.auth, self.remote), host="0.0.0.0", port=self.port,
                                ssl_certfile=cert, ssl_keyfile=key, log_level="warning")
        self._server = uvicorn.Server(config)
        self.error = None

        def run():
            try:
                self._server.run()
            except Exception as ex:   # porta ocupada etc.
                self.error = str(ex)
        self._thread = threading.Thread(target=run, name="local-server", daemon=True)
        self._thread.start()
        self.ctx.monitor.start()
        for _ in range(50):
            if self._server.started or self.error:
                break
            time.sleep(0.1)

    def stop(self) -> None:
        if self._server:
            self._server.should_exit = True
        self.auth.cancel_pairing()

    def pairing_payload(self) -> dict:
        ip = local_ip()
        if not ip or not self.fingerprint:
            raise RuntimeError("Sem rede local ou servidor não iniciado.")
        return {"v": 1, "host": ip, "port": self.port, "code": self.auth.new_pairing_code(),
                "fp": self.fingerprint, "name": socket.gethostname()}

    def pairing_qr_png(self) -> bytes:
        import qrcode
        img = qrcode.make(json.dumps(self.pairing_payload(), separators=(",", ":")))
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return buf.getvalue()
