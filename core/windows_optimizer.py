"""Ajustes do Windows. TODA alteração passa pelo RestoreManager (estado original
gravado antes). Só ajustes documentados, em HKCU (sem administrador) e powercfg.
Não toca em Defender, Firewall, Windows Update, serviços, paginação ou drivers.
"""
from __future__ import annotations

import re
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Any, Optional

from core.restore_manager import RestoreManager

HIGH_PERF_GUID = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"


@dataclass
class RegSetting:
    path: str          # relativo a HKCU
    name: str
    type: str          # REG_DWORD | REG_SZ
    value: Any

    @property
    def key(self) -> str:
        return f"HKCU|{self.path}|{self.name}|{self.type}"


@dataclass
class Tweak:
    id: str
    name: str
    description: str
    mode: str                     # "segura" | "personalizada" | "avancada"
    risk: str
    benefit: str
    settings: list = field(default_factory=list)
    requires_reboot: bool = False  # inclui "sair e entrar novamente"
    min_build: int = 0
    max_build: int = 10**9
    special: Optional[str] = None  # "power_plan"


P = r"Software\Microsoft\Windows\CurrentVersion"
TWEAKS: list[Tweak] = [
    Tweak("game_mode", "Modo de Jogo do Windows", "Prioriza o jogo em primeiro plano.", "segura", "baixo",
          "Menos interferência de tarefas do Windows durante jogos", [RegSetting(r"Software\Microsoft\GameBar", "AutoGameModeEnabled", "REG_DWORD", 1)],
          min_build=15063),
    Tweak("transparency", "Desativar transparências", "Remove o efeito de transparência da interface.", "personalizada",
          "baixo", "Menos uso de GPU/CPU pela interface",
          [RegSetting(P + r"\Themes\Personalize", "EnableTransparency", "REG_DWORD", 0)]),
    Tweak("animations", "Desativar animação de janelas", "Desativa animação ao minimizar/maximizar.", "personalizada",
          "baixo", "Interface mais responsiva em hardware fraco",
          [RegSetting(r"Control Panel\Desktop\WindowMetrics", "MinAnimate", "REG_SZ", "0")], requires_reboot=True),
    Tweak("suggestions", "Desativar sugestões e dicas do Windows", "Remove sugestões no Iniciar e dicas de uso.",
          "personalizada", "baixo", "Menos tarefas de conteúdo em segundo plano",
          [RegSetting(P + r"\ContentDeliveryManager", n, "REG_DWORD", 0) for n in
           ("SystemPaneSuggestionsEnabled", "SubscribedContent-338388Enabled", "SubscribedContent-338389Enabled")]),
    Tweak("background_apps", "Limitar apps UWP em segundo plano", "Impede apps da Microsoft Store de rodar em segundo plano.",
          "personalizada", "médio", "Libera RAM/CPU em PCs com pouca memória",
          [RegSetting(P + r"\BackgroundAccessApplications", "GlobalUserDisabled", "REG_DWORD", 1)], max_build=21999),
    Tweak("visual_fx_best_perf", "Efeitos visuais: melhor desempenho", "Aplica o perfil 'Ajustar para obter o melhor desempenho'.",
          "avancada", "médio", "Menos custo gráfico da interface (aparência mais simples)",
          [RegSetting(P + r"\Explorer\VisualEffects", "VisualFXSetting", "REG_DWORD", 2)], requires_reboot=True),
    Tweak("power_plan_high", "Plano de energia: Alto desempenho", "Mantém a CPU em desempenho máximo.", "avancada", "médio",
          "Menos oscilação de frequência; mais consumo e calor (não recomendado em notebook na bateria)",
          special="power_plan"),
]
BY_ID = {t.id: t for t in TWEAKS}


# ---------------------------------------------------------------- backends
class WinRegistry:
    def read(self, key: str) -> Any:
        import winreg
        _, path, name, _t = key.split("|", 3)
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
                return winreg.QueryValueEx(k, name)[0]
        except FileNotFoundError:
            return None

    def write(self, key: str, value: Any) -> None:
        import winreg
        _, path, name, typ = key.split("|", 3)
        if value is None:   # valor não existia antes -> restaurar = remover
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE) as k:
                    winreg.DeleteValue(k, name)
            except FileNotFoundError:
                pass
            return
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, name, 0, getattr(winreg, typ), value)


class PowerCfg:
    KEY = "powercfg|active"

    def read(self, key: str) -> Any:
        out = subprocess.run(["powercfg", "/getactivescheme"], capture_output=True, text=True,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        m = re.search(r"([0-9a-fA-F-]{36})", out)
        return m.group(1).lower() if m else None

    def write(self, key: str, value: Any) -> None:
        if not value:
            return
        r = subprocess.run(["powercfg", "/setactive", str(value)], capture_output=True, text=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or "powercfg falhou")


class WindowsOptimizer:
    def __init__(self, restore: RestoreManager, registry=None, powercfg=None, build: Optional[int] = None):
        self.restore = restore
        self.registry = registry if registry is not None else (WinRegistry() if sys.platform == "win32" else None)
        self.powercfg = powercfg if powercfg is not None else (PowerCfg() if sys.platform == "win32" else None)
        self.build = build

    def _backend(self, key: str):
        return self.powercfg if key.startswith("powercfg|") else self.registry

    def compatible(self, t: Tweak) -> tuple[bool, str]:
        if self.registry is None:
            return False, "Disponível apenas no Windows."
        if self.build is not None and not (t.min_build <= self.build <= t.max_build):
            return False, f"Build {self.build} fora da faixa compatível ({t.min_build}–{t.max_build})."
        return True, "ok"

    def _items(self, t: Tweak) -> list[tuple[str, Any]]:
        if t.special == "power_plan":
            return [(PowerCfg.KEY, HIGH_PERF_GUID)]
        return [(s.key, s.value) for s in t.settings]

    def state(self, tweak_id: str) -> dict:
        t = BY_ID[tweak_id]
        ok, why = self.compatible(t)
        if not ok:
            return {"compatible": False, "reason": why, "applied": None, "current": None}
        cur = {k: self._backend(k).read(k) for k, _ in self._items(t)}
        applied = all(str(cur[k]).lower() == str(v).lower() for k, v in self._items(t))
        return {"compatible": True, "reason": "ok", "applied": applied, "current": cur}

    def apply(self, tweak_id: str, module: str = "windows_boost") -> list[int]:
        t = BY_ID[tweak_id]
        ok, why = self.compatible(t)
        if not ok:
            raise RuntimeError(why)
        ids = []
        for key, value in self._items(t):
            be = self._backend(key)
            ids.append(self.restore.apply_change(f"{module}:{t.id}", key, value, be.read, be.write,
                                                 requires_reboot=t.requires_reboot))
        return ids

    def restore_tweak(self, tweak_id: str, module: str = "windows_boost") -> int:
        n = 0
        for row in self.restore.history(f"{module}:{tweak_id}"):
            if row["status"] == "aplicada" and self.restore.restore(row["id"], self.write_any):
                n += 1
        return n

    def write_any(self, key: str, value: Any) -> None:
        self._backend(key).write(key, value)

    def restore_all(self) -> dict:
        return self.restore.restore_all(self.write_any)
