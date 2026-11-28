"""Limpeza inteligente: primeiro ANALISA, depois limpa só o que foi selecionado.

Nunca apaga documentos, fotos, vídeos, downloads, saves, pastas de jogos nem
AppData inteiro: só as regras abaixo (raiz + padrão + idade mínima).
"""
from __future__ import annotations

import fnmatch
import glob
import os
import sys
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional

from core import safety_manager as safety


@dataclass
class CleanRule:
    root: str                      # pode conter curingas (glob)
    pattern: str = "*"
    recursive: bool = True
    min_age_days: float = 1.0


@dataclass
class Category:
    id: str
    name: str
    description: str
    rules: list = field(default_factory=list)
    requires_auth: bool = False
    special: Optional[str] = None  # "recycle_bin"


def default_categories(env: Optional[dict] = None) -> list[Category]:
    e = env if env is not None else os.environ
    la, tmp, win = e.get("LOCALAPPDATA"), e.get("TEMP"), e.get("WINDIR")
    j = os.path.join
    cats: list[Category] = []

    def add(cid, name, desc, rules, auth=False, special=None):
        rules = [r for r in rules if r is not None]
        if rules or special:
            cats.append(Category(cid, name, desc, rules, auth, special))

    add("user_temp", "Arquivos temporários do usuário", "Pasta TEMP; só arquivos com mais de 1 dia.",
        [CleanRule(tmp) if tmp else None])
    add("windows_temp", "Temporários do Windows", "Windows\\Temp (pode exigir administrador).",
        [CleanRule(j(win, "Temp")) if win else None])
    add("thumbnails", "Cache de miniaturas", "thumbcache_*.db (o Windows recria).",
        [CleanRule(j(la, "Microsoft", "Windows", "Explorer"), "thumbcache_*.db", False, 0) if la else None])
    add("logs", "Logs e relatórios de erro antigos", "Dumps e relatórios de erro com mais de 7 dias.",
        [CleanRule(j(la, "CrashDumps"), "*", True, 7) if la else None,
         CleanRule(j(la, "Microsoft", "Windows", "WER", "ReportArchive"), "*", True, 7) if la else None])
    add("shader_cache", "Cache de shaders (DirectX/AMD/NVIDIA)",
        "Os jogos recriam, mas podem engasgar na próxima abertura. Requer autorização.",
        [CleanRule(j(la, p), "*", True, 0) for p in ("D3DSCache", j("AMD", "DxCache"), j("NVIDIA", "DXCache"))]
        if la else [], auth=True)
    add("browser_cache", "Cache de navegadores", "Chrome, Edge, Brave e Firefox (somente cache). Requer autorização.",
        [CleanRule(j(la, *p), "*", True, 0) for p in (
            ("Google", "Chrome", "User Data", "Default", "Cache", "Cache_Data"),
            ("Microsoft", "Edge", "User Data", "Default", "Cache", "Cache_Data"),
            ("BraveSoftware", "Brave-Browser", "User Data", "Default", "Cache", "Cache_Data"),
            ("Mozilla", "Firefox", "Profiles", "*", "cache2"))] if la else [], auth=True)
    add("recycle_bin", "Lixeira", "Esvazia a Lixeira. Requer autorização.", [], auth=True, special="recycle_bin")
    return cats


# ---- Lixeira (somente Windows)
def _recycle_info() -> tuple[int, int]:
    import ctypes
    from ctypes import wintypes

    class SHQUERYRBINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("i64Size", ctypes.c_int64), ("i64NumItems", ctypes.c_int64)]
    info = SHQUERYRBINFO()
    info.cbSize = ctypes.sizeof(info)
    if ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info)) != 0:
        return 0, 0
    return int(info.i64NumItems), int(info.i64Size)


def _empty_recycle() -> bool:
    import ctypes
    return ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 0x7) == 0  # sem confirmação/progresso/som


class CleanerEngine:
    def __init__(self, categories: Optional[list] = None, now: Callable[[], float] = time.time,
                 home: Optional[str] = None):
        self.categories = categories if categories is not None else default_categories()
        self.now = now
        self.home = home

    def _files_for(self, cat: Category, protected: list) -> list[tuple[str, int]]:
        found: list[tuple[str, int]] = []
        cutoff = self.now()
        for rule in cat.rules:
            for root in glob.glob(rule.root):
                if not os.path.isdir(root) or os.path.islink(root):
                    continue
                for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
                    if not rule.recursive:
                        dirnames[:] = []
                    for fn in filenames:
                        if not fnmatch.fnmatch(fn.lower(), rule.pattern.lower()):
                            continue
                        fp = os.path.join(dirpath, fn)
                        try:
                            if os.path.islink(fp):
                                continue
                            st = os.stat(fp)
                        except OSError:
                            continue
                        if safety.is_path_protected(fp, self.home):
                            protected.append(fp)
                            continue
                        if (cutoff - st.st_mtime) < rule.min_age_days * 86400:
                            continue
                        found.append((fp, st.st_size))
        return found

    def scan(self) -> dict:
        protected: list[str] = []
        cats, files = [], {}
        for c in self.categories:
            if c.special == "recycle_bin":
                n, size = (0, 0)
                if sys.platform == "win32":
                    try:
                        n, size = _recycle_info()
                    except Exception:
                        pass
                files[c.id] = []
                cats.append(self._row(c, n, size))
                continue
            fl = self._files_for(c, protected)
            files[c.id] = fl
            cats.append(self._row(c, len(fl), sum(s for _, s in fl)))
        return {"categories": cats, "protected": protected, "_files": files,
                "total_files": sum(c["files"] for c in cats if not c["requires_auth"]),
                "total_bytes": sum(c["bytes"] for c in cats if not c["requires_auth"])}

    @staticmethod
    def _row(c: Category, n: int, size: int) -> dict:
        return {"id": c.id, "name": c.name, "description": c.description, "files": n, "bytes": size,
                "requires_auth": c.requires_auth, "selected_by_default": not c.requires_auth}

    def clean(self, scan: dict, selected: Iterable[str], authorized: Iterable[str] = ()) -> dict:
        selected, authorized = set(selected), set(authorized)
        freed, deleted, errors, skipped = 0, 0, [], []
        by_id = {c.id: c for c in self.categories}
        for cid in selected:
            cat = by_id.get(cid)
            if cat is None:
                continue
            if cat.requires_auth and cid not in authorized:
                skipped.append(cid)
                continue
            if cat.special == "recycle_bin":
                if sys.platform == "win32":
                    try:
                        before = next((r["bytes"] for r in scan["categories"] if r["id"] == cid), 0)
                        if _empty_recycle():
                            freed += before
                    except Exception as ex:
                        errors.append(f"lixeira: {ex}")
                continue
            for fp, size in scan["_files"].get(cid, []):
                try:  # revalida: o arquivo pode ter mudado entre análise e limpeza
                    if os.path.islink(fp) or safety.is_path_protected(fp, self.home):
                        continue
                    os.remove(fp)
                    freed += size
                    deleted += 1
                except OSError as ex:
                    errors.append(f"{fp}: {ex.strerror or ex}")
            self._prune_empty_dirs(cat)
        return {"freed_bytes": freed, "deleted_files": deleted, "errors": errors[:50],
                "error_count": len(errors), "skipped_unauthorized": skipped}

    def _prune_empty_dirs(self, cat: Category) -> None:
        for rule in cat.rules:
            if rule.pattern != "*":
                continue
            for root in glob.glob(rule.root):
                for dirpath, _, _ in os.walk(root, topdown=False, followlinks=False):
                    if dirpath != root:
                        try:
                            os.rmdir(dirpath)  # só remove se vazio
                        except OSError:
                            pass
