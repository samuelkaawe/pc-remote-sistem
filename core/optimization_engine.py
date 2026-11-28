"""Orquestra: analisar -> montar plano -> (usuário autoriza) -> executar -> relatório antes/depois.
Só executa ações com implementação real (tweaks do windows_optimizer e limpeza segura).
"""
from __future__ import annotations

import time
from typing import Callable, Iterable, Optional

import psutil

from core import adaptive_engine, hardware_detection
from core import windows_optimizer as wo
from core.cleaner_engine import CleanerEngine

MODE_ALLOWS = {"segura": {"segura"}, "personalizada": {"segura", "personalizada"},
               "avancada": {"segura", "personalizada", "avancada"}}
# recomendação do motor adaptativo -> tweaks que a implementam
REC_TO_TWEAKS = {"game_mode": ["game_mode"], "visual_effects": ["transparency", "animations"],
                 "background_limit": ["background_apps"]}


def metrics_now() -> dict:
    vm = psutil.virtual_memory()
    return {"ram_used_gb": round((vm.total - vm.available) / 2**30, 2), "ram_percent": vm.percent,
            "cpu_percent": psutil.cpu_percent(interval=0.5), "processes": len(psutil.pids())}


class OptimizationEngine:
    def __init__(self, restore, optimizer: wo.WindowsOptimizer, cleaner: CleanerEngine,
                 snapshot_fn: Callable[[], dict] = hardware_detection.collect_snapshot):
        self.restore, self.optimizer, self.cleaner, self.snapshot_fn = restore, optimizer, cleaner, snapshot_fn
        self.last_snapshot: Optional[dict] = None
        self.last_analysis: Optional[dict] = None
        self.last_run: Optional[dict] = None

    def analyze(self) -> dict:
        snap = self.snapshot_fn()
        self.last_snapshot, self.last_analysis = snap, adaptive_engine.analyze(snap)
        return {"snapshot": snap, "analysis": self.last_analysis}

    def plan(self, mode: str = "segura", analysis: Optional[dict] = None) -> list[dict]:
        if mode not in MODE_ALLOWS:
            raise ValueError("modo inválido")
        analysis = analysis or (self.last_analysis or self.analyze()["analysis"])
        allowed, actions, seen = MODE_ALLOWS[mode], [], set()
        for rec in analysis["recommendations"]:
            if rec["status"] != "recomendado":
                continue
            if rec["id"] == "temp_cleanup":
                actions.append({"id": "cleanup", "kind": "cleanup", "name": rec["name"], "risk": "baixo",
                                "benefit": rec["benefit"], "requires_reboot": False, "reversible": False})
                continue
            for tid in REC_TO_TWEAKS.get(rec["id"], []):
                t = wo.BY_ID[tid]
                if t.mode in allowed and tid not in seen and self.optimizer.compatible(t)[0]:
                    seen.add(tid)
                    actions.append(self._tweak_action(t, rec["why"]))
        if mode == "avancada":   # ajustes avançados: listados e explicados individualmente
            for t in wo.TWEAKS:
                if t.mode == "avancada" and t.id not in seen and self.optimizer.compatible(t)[0]:
                    actions.append(self._tweak_action(t, t.description))
        return actions

    @staticmethod
    def _tweak_action(t: wo.Tweak, why: str) -> dict:
        return {"id": t.id, "kind": "tweak", "name": t.name, "risk": t.risk, "benefit": t.benefit,
                "why": why, "requires_reboot": t.requires_reboot, "reversible": True}

    def execute(self, actions: list[dict], authorized_ids: Iterable[str]) -> dict:
        authorized = set(authorized_ids)
        before, started = metrics_now(), time.time()
        applied, failed, skipped, cleanup = [], [], [], None
        for a in actions:
            if a["id"] not in authorized:
                skipped.append(a["id"])
                continue
            try:
                if a["kind"] == "cleanup":
                    scan = self.cleaner.scan()
                    sel = [c["id"] for c in scan["categories"] if c["selected_by_default"]]
                    cleanup = self.cleaner.clean(scan, sel)
                    applied.append({"id": a["id"], "name": a["name"]})
                else:
                    ids = self.optimizer.apply(a["id"])
                    applied.append({"id": a["id"], "name": a["name"], "change_ids": ids,
                                    "requires_reboot": a["requires_reboot"]})
            except Exception as ex:
                failed.append({"id": a["id"], "name": a["name"], "error": str(ex)})
        after = metrics_now()
        self.last_run = {
            "ts": started, "applied": applied, "failed": failed, "skipped": skipped, "cleanup": cleanup,
            "before": before, "after": after,
            "delta": {k: round(after[k] - before[k], 2) for k in before},
            "needs_reboot": any(x.get("requires_reboot") for x in applied),
            "note": "Medições instantâneas (podem variar). Nenhum ganho de FPS é afirmado sem teste dedicado.",
        }
        return self.last_run
