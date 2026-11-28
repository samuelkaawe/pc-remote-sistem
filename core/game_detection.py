"""Game Boost: detecta jogos, aplica ajustes TEMPORÁRIOS autorizados e restaura ao fechar.
Não encerra processos sozinho: apenas sugere candidatos (process_engine.heavy_processes).
"""
from __future__ import annotations

import json
import os
from typing import Callable, Optional

import psutil

GAME_PROFILES = {
    "leve": "Jogos leves", "dx11": "Jogos DirectX 11", "dx12": "Jogos DirectX 12",
    "vulkan": "Jogos Vulkan", "pesado": "Jogos pesados", "rocket_league": "Rocket League",
}
KNOWN_GAMES = {  # exe (minúsculo) -> (nome, perfil)
    "rocketleague.exe": ("Rocket League", "rocket_league"),
    "csgo.exe": ("Counter-Strike (CSGO)", "dx11"), "cs2.exe": ("Counter-Strike 2", "vulkan"),
    "fortniteclient-win64-shipping.exe": ("Fortnite", "dx12"),
    "gta5.exe": ("GTA V", "dx11"), "gta5_enhanced.exe": ("GTA V Enhanced", "dx12"),
    "javaw.exe": ("Minecraft (Java)", "leve"), "valorant-win64-shipping.exe": ("VALORANT", "dx11"),
    "eldenring.exe": ("Elden Ring", "pesado"), "cyberpunk2077.exe": ("Cyberpunk 2077", "pesado"),
}


def graphics_recommendation(snapshot: dict, profile: str, resolution: Optional[tuple] = None) -> list[str]:
    """Texto de recomendação baseado em dados reais (VRAM/RAM); sem prometer FPS."""
    gpus = snapshot.get("gpus") or []
    vram = max((g.get("vram_mb") or 0 for g in gpus), default=0)
    ram = (snapshot.get("ram") or {}).get("total_gb")
    tips = []
    if not vram:
        tips.append("VRAM não detectada: não é possível recomendar texturas com segurança.")
    elif vram <= 2048:
        tips.append("VRAM ≤ 2 GB: texturas baixas e sombras baixas; evite resolução acima da nativa.")
    elif vram <= 4096:
        tips.append("VRAM de 4 GB: texturas médias, sombras médias; desative efeitos pesados (SSAO, volumétricos).")
    else:
        tips.append("VRAM ≥ 6 GB: texturas altas costumam caber; ajuste sombras conforme o desempenho medido.")
    if resolution:
        tips.append(f"Resolução do monitor: {resolution[0]}×{resolution[1]} — prefira a resolução nativa e reduza qualidade antes de reduzir resolução.")
    if ram is not None and ram <= 8:
        tips.append("RAM ≤ 8 GB: feche navegador e launchers pesados antes de jogar.")
    tips.append("Upscaling: só use a tecnologia listada como suportada pela sua GPU/driver no próprio jogo.")
    if profile in ("pesado", "dx12"):
        tips.append("Jogo pesado/DX12: monitore VRAM no Live Monitor para identificar estouro.")
    return tips


def screen_resolution() -> Optional[tuple]:
    try:
        import ctypes
        u = ctypes.windll.user32
        return (u.GetSystemMetrics(0), u.GetSystemMetrics(1))
    except Exception:
        return None


class GameManager:
    def __init__(self, profiles_path: Optional[str] = None):
        self.profiles_path = profiles_path
        self.custom: dict[str, tuple[str, str]] = {}
        self.active: Optional[dict] = None   # {"exe","name","profile","changes":[ids]}
        self.auto_mode = True
        self._load()

    def _load(self):
        if self.profiles_path and os.path.exists(self.profiles_path):
            try:
                with open(self.profiles_path, encoding="utf-8") as f:
                    self.custom = {k: tuple(v) for k, v in json.load(f).get("custom_games", {}).items()}
            except Exception:
                self.custom = {}

    def _save(self):
        if self.profiles_path:
            os.makedirs(os.path.dirname(self.profiles_path) or ".", exist_ok=True)
            with open(self.profiles_path, "w", encoding="utf-8") as f:
                json.dump({"custom_games": self.custom}, f, ensure_ascii=False, indent=2)

    def add_game(self, exe_name: str, display_name: str, profile: str = "pesado"):
        if profile not in GAME_PROFILES:
            raise ValueError("perfil inválido")
        self.custom[exe_name.lower()] = (display_name, profile)
        self._save()

    def catalog(self) -> dict:
        return {**KNOWN_GAMES, **self.custom}

    def running_games(self) -> list[dict]:
        cat, found = self.catalog(), []
        for p in psutil.process_iter(["pid", "name"]):
            try:
                n = (p.info["name"] or "").lower()
                if n in cat:
                    found.append({"pid": p.info["pid"], "exe": n, "name": cat[n][0], "profile": cat[n][1]})
            except psutil.NoSuchProcess:
                pass
        return found

    def activate(self, game: dict, apply_fn: Callable[[], list[int]]) -> None:
        """apply_fn aplica os ajustes temporários (via RestoreManager) e devolve ids das mudanças."""
        if self.active:
            return
        self.active = {**game, "changes": apply_fn()}

    def deactivate(self, restore_fn: Callable[[list[int]], int]) -> int:
        if not self.active:
            return 0
        n = restore_fn(self.active["changes"])
        self.active = None
        return n

    def poll(self, apply_fn, restore_fn) -> Optional[str]:
        """Chamar periodicamente no modo automático. Retorna 'start'/'stop'/None."""
        if not self.auto_mode:
            return None
        running = self.running_games()
        if self.active is None and running:
            self.activate(running[0], apply_fn)
            return "start"
        if self.active and not any(g["pid"] == self.active["pid"] for g in running):
            self.deactivate(restore_fn)
            return "stop"
        return None
