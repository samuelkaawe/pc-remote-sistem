"""Lista, classifica e (com confirmação) encerra processos não essenciais."""
from __future__ import annotations

import os
import time
from typing import Optional

import psutil

from core import safety_manager as safety


class ProcessSampler:
    def __init__(self, own_pid: Optional[int] = None):
        self.own_pid = own_pid if own_pid is not None else os.getpid()
        self._prev: dict[int, tuple[float, int]] = {}
        self._ncpu = psutil.cpu_count(logical=True) or 1

    def sample(self) -> list[dict]:
        now, rows = time.time(), []
        for p in psutil.process_iter(["pid", "name", "memory_info"]):
            try:
                pid, name = p.info["pid"], p.info["name"]
                cpu = p.cpu_percent(None) / self._ncpu
                mem = p.info["memory_info"].rss if p.info["memory_info"] else None
                disk_bps, io_total = None, None
                try:
                    io = p.io_counters()
                    io_total = io.read_bytes + io.write_bytes
                except (psutil.AccessDenied, AttributeError, NotImplementedError):
                    pass
                if io_total is not None:
                    prev = self._prev.get(pid)
                    if prev and now > prev[0]:
                        disk_bps = max(0, (io_total - prev[1]) / (now - prev[0]))
                    self._prev[pid] = (now, io_total)
                try:
                    exe = p.exe() or None
                except (psutil.AccessDenied, psutil.ZombieProcess):
                    exe = None
                rows.append({"pid": pid, "name": name, "cpu_percent": round(cpu, 1),
                             "ram_mb": round(mem / 1048576, 1) if mem is not None else None,
                             "disk_bps": disk_bps, "app": exe,
                             "class": safety.classify_process(name, pid, self.own_pid)})
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        alive = {r["pid"] for r in rows}
        self._prev = {k: v for k, v in self._prev.items() if k in alive}
        return rows


def heavy_processes(rows: list[dict], top: int = 10) -> list[dict]:
    """Candidatos pesados que o usuário PODE encerrar (nunca Essencial/Sistema)."""
    ok = [r for r in rows if r["class"] not in ("Essencial", "Sistema") and r["ram_mb"] is not None]
    return sorted(ok, key=lambda r: (r["ram_mb"] + r["cpu_percent"] * 10), reverse=True)[:top]


def terminate(pid: int, confirmed: bool, own_pid: Optional[int] = None) -> dict:
    if not confirmed:
        return {"ok": False, "reason": "Encerramento exige confirmação do usuário."}
    try:
        p = psutil.Process(pid)
        allowed, why = safety.can_terminate(p.name(), pid, own_pid if own_pid is not None else os.getpid())
        if not allowed:
            return {"ok": False, "reason": why}
        p.terminate()
        try:
            p.wait(3)
        except psutil.TimeoutExpired:
            return {"ok": False, "reason": "O processo não encerrou em 3 s (não foi forçado)."}
        return {"ok": True, "reason": "encerrado"}
    except psutil.NoSuchProcess:
        return {"ok": False, "reason": "Processo não existe mais."}
    except psutil.AccessDenied:
        return {"ok": False, "reason": "Acesso negado (pode exigir administrador)."}
