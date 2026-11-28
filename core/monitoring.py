"""Monitor leve de hardware. Uma única thread coleta; UI e servidor móvel
apenas LEEM `latest()`/`history()` (sem leituras duplicadas).

GPU/temperaturas dependem de provedores:
  - NVIDIA: NVML (pacote nvidia-ml-py) — uso, temperatura, VRAM.
  - AMD/Intel/CPU: sensores do LibreHardwareMonitor via WMI (root/LibreHardwareMonitor),
    SE o programa estiver aberto. Sem provedor => None ("Não disponível").
Nada é estimado ou inventado.
"""
from __future__ import annotations

import json
import threading
import time
from collections import deque
from typing import Callable, Optional

import psutil

Runner = Callable[[str], str]


class NvmlProvider:
    def __init__(self):
        import pynvml  # nvidia-ml-py
        pynvml.nvmlInit()
        self.nv = pynvml
        self.h = pynvml.nvmlDeviceGetHandleByIndex(0)

    def read(self) -> dict:
        nv = self.nv
        u = nv.nvmlDeviceGetUtilizationRates(self.h)
        m = nv.nvmlDeviceGetMemoryInfo(self.h)
        name = nv.nvmlDeviceGetName(self.h)
        return {"name": name.decode() if isinstance(name, bytes) else name,
                "percent": float(u.gpu), "temp_c": float(nv.nvmlDeviceGetTemperature(self.h, 0)),
                "vram_used_mb": round(m.used / 1048576), "vram_total_mb": round(m.total / 1048576)}


class LhmProvider:
    """Lê sensores expostos pelo LibreHardwareMonitor (precisa estar rodando)."""
    SCRIPT = ("Get-CimInstance -Namespace root/LibreHardwareMonitor -ClassName Sensor "
              "-ErrorAction SilentlyContinue | Select-Object Name,SensorType,Value,Identifier "
              "| ConvertTo-Json -Compress")

    def __init__(self, runner: Runner, refresh_s: float = 5.0):
        self.runner, self.refresh_s, self._t, self._cache = runner, refresh_s, 0.0, {}

    def read(self) -> dict:
        if time.time() - self._t < self.refresh_s:
            return self._cache
        self._t = time.time()
        try:
            raw = self.runner(self.SCRIPT).strip()
            rows = json.loads(raw) if raw else []
            rows = rows if isinstance(rows, list) else [rows]
        except Exception:
            rows = []
        out: dict = {}
        for r in rows:
            ident, typ, val, name = (r.get("Identifier") or ""), r.get("SensorType"), r.get("Value"), r.get("Name") or ""
            if val is None:
                continue
            if ident.startswith("/gpu") and typ == "Temperature" and "gpu_temp" not in out:
                out["gpu_temp"] = float(val)
            elif ident.startswith("/gpu") and typ == "Load" and "Core" in name and "gpu_load" not in out:
                out["gpu_load"] = float(val)
            elif ident.startswith(("/intelcpu", "/amdcpu")) and typ == "Temperature":
                if "package" in name.lower() or "cpu_temp" not in out:
                    out["cpu_temp"] = float(val)
        self._cache = out
        return out


class Monitor:
    def __init__(self, interval: float = 1.0, nvml: Optional[NvmlProvider] = None,
                 lhm: Optional[LhmProvider] = None, alert_cb: Optional[Callable[[dict], list]] = None,
                 max_samples: int = 7200):
        self.interval, self.nvml, self.lhm, self.alert_cb = interval, nvml, lhm, alert_cb
        self._hist: deque = deque(maxlen=max_samples)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._prev_disk = self._prev_net = None
        self.game_name: Optional[str] = None
        self.subscribers: list[Callable[[dict], None]] = []
        psutil.cpu_percent(None)

    def sample_once(self) -> dict:
        now = time.time()
        vm = psutil.virtual_memory()
        freq = psutil.cpu_freq()
        disk_r = disk_w = net_d = net_u = None
        dio, nio = psutil.disk_io_counters(), psutil.net_io_counters()
        if dio and self._prev_disk:
            dt = now - self._prev_disk[0]
            disk_r, disk_w = (dio.read_bytes - self._prev_disk[1]) / dt, (dio.write_bytes - self._prev_disk[2]) / dt
        if nio and self._prev_net:
            dt = now - self._prev_net[0]
            net_d, net_u = (nio.bytes_recv - self._prev_net[1]) / dt, (nio.bytes_sent - self._prev_net[2]) / dt
        self._prev_disk = (now, dio.read_bytes, dio.write_bytes) if dio else None
        self._prev_net = (now, nio.bytes_recv, nio.bytes_sent) if nio else None
        try:
            du = psutil.disk_usage("C:\\" if psutil.WINDOWS else "/")
            free_gb, total_gb = round(du.free / 2**30, 1), round(du.total / 2**30, 1)
        except Exception:
            free_gb = total_gb = None

        gpu = {"name": None, "percent": None, "temp_c": None, "vram_used_mb": None, "vram_total_mb": None}
        cpu_temp = None
        if self.nvml:
            try:
                gpu.update(self.nvml.read())
            except Exception:
                pass
        if self.lhm:
            s = self.lhm.read()
            if gpu["percent"] is None:
                gpu["percent"] = s.get("gpu_load")
            if gpu["temp_c"] is None:
                gpu["temp_c"] = s.get("gpu_temp")
            cpu_temp = s.get("cpu_temp")
        if cpu_temp is None and hasattr(psutil, "sensors_temperatures"):
            try:
                for entries in psutil.sensors_temperatures().values():
                    if entries:
                        cpu_temp = entries[0].current
                        break
            except Exception:
                pass

        sample = {
            "ts": now,
            "cpu": {"percent": psutil.cpu_percent(None), "freq_mhz": round(freq.current) if freq else None,
                    "temp_c": cpu_temp},
            "ram": {"percent": vm.percent, "used_gb": round((vm.total - vm.available) / 2**30, 2),
                    "total_gb": round(vm.total / 2**30, 2)},
            "gpu": gpu,
            "disk": {"read_bps": disk_r, "write_bps": disk_w, "free_gb": free_gb, "total_gb": total_gb},
            "net": {"down_bps": net_d, "up_bps": net_u},
            "fps": None,   # sem fonte confiável integrada (PENDENTE: PresentMon)
            "game": self.game_name,
            "alerts": [],
        }
        if self.alert_cb:
            try:
                sample["alerts"] = self.alert_cb(sample)
            except Exception:
                pass
        with self._lock:
            self._hist.append(sample)
        for cb in list(self.subscribers):
            try:
                cb(sample)
            except Exception:
                pass
        return sample

    def _loop(self):
        while not self._stop.wait(self.interval):
            try:
                self.sample_once()
            except Exception:
                pass

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="monitor", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and not self._stop.is_set())

    def latest(self) -> Optional[dict]:
        with self._lock:
            return self._hist[-1] if self._hist else None

    def history(self, seconds: Optional[float] = None) -> list[dict]:
        with self._lock:
            data = list(self._hist)
        if seconds is None:
            return data
        cutoff = time.time() - seconds
        return [s for s in data if s["ts"] >= cutoff]
