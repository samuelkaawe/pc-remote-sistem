"""Pareamento temporário + tokens aleatórios + sessões que expiram + revogação."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from typing import Callable, Optional

from server.device_manager import DeviceManager


class AuthError(Exception):
    def __init__(self, message: str, status: int = 401):
        super().__init__(message)
        self.status = status


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class AuthService:
    def __init__(self, devices: DeviceManager, approve_cb: Optional[Callable[[str, str], bool]] = None,
                 pairing_ttl_s: float = 120, token_ttl_days: float = 30, max_attempts: int = 5,
                 lockout_s: float = 300, now: Callable[[], float] = time.time):
        self.devices, self.approve_cb = devices, approve_cb
        self.pairing_ttl_s, self.token_ttl_s = pairing_ttl_s, token_ttl_days * 86400
        self.max_attempts, self.lockout_s, self.now = max_attempts, lockout_s, now
        self._code: Optional[tuple[str, float]] = None
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    # ---- pareamento
    def new_pairing_code(self) -> str:
        with self._lock:
            code = secrets.token_urlsafe(12)
            self._code = (code, self.now() + self.pairing_ttl_s)
            return code

    def cancel_pairing(self) -> None:
        with self._lock:
            self._code = None

    def _locked(self, ip: str) -> bool:
        cutoff = self.now() - self.lockout_s
        self._fails[ip] = [t for t in self._fails.get(ip, []) if t > cutoff]
        return len(self._fails[ip]) >= self.max_attempts

    def pair(self, code: str, device_name: str, ip: str = "") -> dict:
        with self._lock:
            if self._locked(ip):
                raise AuthError("Muitas tentativas. Aguarde alguns minutos.", 429)
            cur = self._code
            if not cur or self.now() > cur[1] or not hmac.compare_digest(cur[0], code or ""):
                self._fails.setdefault(ip, []).append(self.now())
                raise AuthError("Código de pareamento inválido ou expirado.")
            self._code = None                      # uso único
        name = (device_name or "Dispositivo").strip()[:60]
        if not (self.approve_cb and self.approve_cb(name, ip)):   # confirmação no PC; padrão = negar
            raise AuthError("Pareamento não aprovado no computador.", 403)
        token = secrets.token_urlsafe(32)
        did = self.devices.add(name, hash_token(token), self.token_ttl_s, ip)
        d = self.devices.get(did)
        return {"token": token, "device_id": did, "expires": d["expires"],
                "permissions": {"monitor": True, "control": False}}

    # ---- sessões
    def authenticate(self, token: Optional[str], need: str = "monitor", ip: str = "") -> dict:
        if not token:
            raise AuthError("Token ausente.")
        d = self.devices.by_hash(hash_token(token))
        if not d or d["revoked"]:
            raise AuthError("Acesso revogado ou desconhecido.")
        if self.now() > d["expires"]:
            raise AuthError("Sessão expirada. Pareie novamente.")
        if need == "control" and not d["perm_control"]:
            raise AuthError("Este dispositivo não tem permissão de controle.", 403)
        if need == "monitor" and not d["perm_monitor"]:
            raise AuthError("Sem permissão de monitoramento.", 403)
        self.devices.touch(d["id"], ip)
        return d

    def still_valid(self, device_id: int) -> bool:
        d = self.devices.get(device_id)
        return bool(d and not d["revoked"] and self.now() <= d["expires"])
