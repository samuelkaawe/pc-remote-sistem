"""Regras de segurança centralizadas: o que NUNCA pode ser encerrado/apagado."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable, Optional

ESSENTIAL = {
    "system", "system idle process", "registry", "smss.exe", "csrss.exe", "wininit.exe",
    "services.exe", "lsass.exe", "winlogon.exe", "lsm.exe", "memory compression",
    "secure system", "dwm.exe", "explorer.exe", "fontdrvhost.exe", "sihost.exe",
    "ctfmon.exe", "audiodg.exe", "msmpeng.exe", "nissrv.exe", "securityhealthservice.exe",
    "securityhealthsystray.exe", "mpdefendercoreservice.exe", "taskmgr.exe",
}
SYSTEM_HINTS = {
    "svchost.exe", "dllhost.exe", "conhost.exe", "runtimebroker.exe", "searchindexer.exe",
    "spoolsv.exe", "wudfhost.exe", "taskhostw.exe", "shellexperiencehost.exe",
    "startmenuexperiencehost.exe", "searchhost.exe", "textinputhost.exe", "wmiprvse.exe",
    "backgroundtaskhost.exe", "applicationframehost.exe", "dashost.exe", "sppsvc.exe",
    "igfxem.exe", "radeonsoftware.exe", "amdrsserv.exe", "nvcontainer.exe", "nvdisplay.container.exe",
}
DISPENSABLE_HINTS = {
    "onedrive.exe", "teams.exe", "ms-teams.exe", "skype.exe", "spotify.exe", "discord.exe",
    "steamwebhelper.exe", "epicwebhelper.exe", "adobeupdateservice.exe", "googleupdate.exe",
    "msedgewebview2.exe", "yourphone.exe", "phoneexperiencehost.exe", "cortana.exe",
    "gamebar.exe", "gamebarftserver.exe", "widgets.exe",
}
PROTECTED_USER_DIRS = ("Documents", "Pictures", "Videos", "Downloads", "Desktop", "Music",
                       "Saved Games", "OneDrive", "Contacts", "Favorites")
PROTECTED_PART_NAMES = {"steamapps", "saves", "savegames", "save games", "saved games", "my games", "winsxs",
                        "documents", "pictures", "videos", "downloads", "desktop", "music",
                        "system32", "syswow64", "installer", "servicing"}

CLASSES = ("Essencial", "Sistema", "Aplicativo", "Potencialmente dispensável")


def classify_process(name: Optional[str], pid: Optional[int] = None, own_pid: Optional[int] = None) -> str:
    n = (name or "").lower()
    if pid in (0, 4) or (own_pid is not None and pid == own_pid) or n in ESSENTIAL:
        return "Essencial"
    if n in SYSTEM_HINTS:
        return "Sistema"
    if n in DISPENSABLE_HINTS:
        return "Potencialmente dispensável"
    return "Aplicativo"


def can_terminate(name: Optional[str], pid: Optional[int], own_pid: Optional[int] = None) -> tuple[bool, str]:
    cls = classify_process(name, pid, own_pid)
    if cls in ("Essencial", "Sistema"):
        return False, f"Processo classificado como {cls}: encerramento bloqueado."
    return True, "ok"


def _norm(p: str) -> Path:
    return Path(os.path.normcase(os.path.abspath(p)))


def is_path_protected(path: str, home: Optional[str] = None, extra: Iterable[str] = ()) -> bool:
    p = _norm(path)
    home_p = _norm(home or os.path.expanduser("~"))
    for d in PROTECTED_USER_DIRS:
        base = _norm(str(home_p / d))
        if base == p or base in p.parents:
            return True
    if any(part.lower() in PROTECTED_PART_NAMES for part in p.parts):
        return True
    for e in extra:
        ep = _norm(e)
        if ep == p or ep in p.parents:
            return True
    return False


def is_within(path: str, root: str) -> bool:
    p, r = _norm(path), _norm(root)
    return p == r or r in p.parents
