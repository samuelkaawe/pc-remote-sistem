"""Contêiner único dos serviços (usado pela UI e pelo servidor móvel)."""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from typing import Optional

from core import hardware_detection as hd
from core import windows_optimizer as wo
from core.alert_manager import AlertManager
from core.cleaner_engine import CleanerEngine
from core.game_detection import GameManager
from core.monitoring import LhmProvider, Monitor, NvmlProvider
from core.optimization_engine import OptimizationEngine
from core.process_engine import ProcessSampler
from core.restore_manager import RestoreManager


def data_dir() -> str:
    base = os.environ.get("APPDATA") if sys.platform == "win32" else os.path.expanduser("~/.local/share")
    d = os.path.join(base or ".", "SmartPCBoost")
    os.makedirs(d, exist_ok=True)
    return d


class AppContext:
    def __init__(self, directory: Optional[str] = None):
        self.dir = directory or data_dir()
        self.settings_path = os.path.join(self.dir, "settings.json")
        self.settings = self._load_settings()
        self.restore = RestoreManager(os.path.join(self.dir, "history.db"))
        snapshot = hd.collect_snapshot()
        self.snapshot_cache = (time.time(), snapshot)
        build = snapshot["os"].get("build")
        self.optimizer = wo.WindowsOptimizer(self.restore, build=build)
        self.cleaner = CleanerEngine()
        self.engine = OptimizationEngine(self.restore, self.optimizer, self.cleaner)
        self.alerts = AlertManager(self.settings.get("thresholds"))
        nvml = None
        try:
            nvml = NvmlProvider()
        except Exception:
            pass
        lhm = LhmProvider(hd.powershell_runner) if sys.platform == "win32" else None
        self.monitor = Monitor(interval=float(self.settings.get("interval_s", 1.0)), nvml=nvml, lhm=lhm,
                               alert_cb=self.alerts.check)
        self.processes = ProcessSampler()
        self.games = GameManager(os.path.join(self.dir, "profiles.json"))
        self._lock = threading.Lock()
        self._watch_stop = threading.Event()

    # ---- configurações
    def _load_settings(self) -> dict:
        try:
            with open(self.settings_path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def save_settings(self) -> None:
        self.settings["thresholds"] = self.alerts.t
        with open(self.settings_path, "w", encoding="utf-8") as f:
            json.dump(self.settings, f, ensure_ascii=False, indent=2)

    def snapshot(self, max_age_s: float = 60, force: bool = False) -> dict:
        with self._lock:
            ts, snap = self.snapshot_cache
            if force or time.time() - ts > max_age_s:
                snap = hd.collect_snapshot()
                self.snapshot_cache = (time.time(), snap)
            return snap

    # ---- Game Boost (compartilhado entre UI e controle remoto)
    def game_boost_on(self, game: Optional[dict] = None) -> list[int]:
        if self.games.active is not None:
            return self.games.active["changes"]
        ids = self.optimizer.apply("game_mode", module="game_boost")
        if self.games.active is None:
            self.games.active = {"exe": (game or {}).get("exe", "manual"), "name": (game or {}).get("name", "Manual"),
                                 "pid": (game or {}).get("pid"), "profile": (game or {}).get("profile", "pesado"),
                                 "changes": ids}
        self.monitor.game_name = self.games.active["name"]
        return ids

    def game_boost_off(self) -> int:
        n = 0
        if self.games.active:
            n = self.games.deactivate(lambda ids: sum(self.restore.restore(i, self.optimizer.write_any) for i in ids))
        self.monitor.game_name = None
        return n

    def start_game_watcher(self, interval_s: float = 3.0) -> None:
        # A detecção usa game_boost_on/off para manter UI, monitor e histórico consistentes.
        def watch():
            while not self._watch_stop.wait(interval_s):
                try:
                    if not self.games.auto_mode:
                        continue
                    running = self.games.running_games()
                    if self.games.active is None and running:
                        self.game_boost_on(running[0])
                    elif self.games.active and self.games.active.get("pid") is not None \
                            and not any(g["pid"] == self.games.active["pid"] for g in running):
                        self.game_boost_off()
                except Exception:
                    pass
        threading.Thread(target=watch, name="game-watcher", daemon=True).start()

    def shutdown(self) -> None:
        self._watch_stop.set()
        self.monitor.stop()
        self.game_boost_off()   # restaura ajustes temporários ao sair
