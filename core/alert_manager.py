"""Alertas inteligentes com limites configuráveis e antirrepetição."""
from __future__ import annotations

import time
from typing import Callable, Optional

DEFAULT_THRESHOLDS = {"cpu_percent": 90, "ram_percent": 90, "gpu_percent": 98, "temp_c": 85,
                      "disk_free_percent": 10, "disk_free_gb": 10, "cooldown_s": 300}


class AlertManager:
    def __init__(self, thresholds: Optional[dict] = None, now: Callable[[], float] = time.time):
        self.t = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
        self.now = now
        self._last: dict[str, float] = {}
        self.log: list[dict] = []

    def set_threshold(self, key: str, value: float) -> None:
        if key not in DEFAULT_THRESHOLDS:
            raise KeyError(key)
        self.t[key] = value

    def _emit(self, key: str, msg: str, out: list) -> None:
        n = self.now()
        out.append(msg)  # a amostra sempre mostra o estado atual
        if n - self._last.get(key, 0) >= self.t["cooldown_s"]:
            self._last[key] = n
            self.log.append({"ts": n, "key": key, "message": msg})

    def check(self, s: dict) -> list[str]:
        out: list[str] = []
        t = self.t
        if (s["cpu"]["percent"] or 0) >= t["cpu_percent"]:
            self._emit("cpu", f"Uso de CPU alto: {s['cpu']['percent']:.0f}%", out)
        if (s["ram"]["percent"] or 0) >= t["ram_percent"]:
            self._emit("ram", f"Uso de RAM alto: {s['ram']['percent']:.0f}%", out)
        g = s["gpu"]["percent"]
        if g is not None and g >= t["gpu_percent"]:
            self._emit("gpu", f"Uso de GPU muito alto: {g:.0f}%", out)
        for label, v in (("CPU", s["cpu"]["temp_c"]), ("GPU", s["gpu"]["temp_c"])):
            if v is not None and v >= t["temp_c"]:
                self._emit("temp_" + label, f"Temperatura da {label} elevada: {v:.0f} °C — verifique a refrigeração.", out)
        free, total = s["disk"]["free_gb"], s["disk"]["total_gb"]
        if free is not None and total:
            if free < t["disk_free_gb"] or (free / total * 100) < t["disk_free_percent"]:
                self._emit("disk", f"Pouco espaço livre no disco: {free} GB", out)
        return out

    def sensor_failure(self, what: str) -> str:
        msg = f"Sensor indisponível: {what}"
        self._emit("sensor_" + what, msg, [])
        return msg
