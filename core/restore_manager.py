"""Sistema próprio de reversão (SQLite).

Fluxo obrigatório para qualquer alteração:
    change_id = rm.apply_change(module, key, new_value, reader, writer, ...)
O estado anterior é lido e gravado ANTES de escrever. Se a escrita falhar,
nada é registrado como aplicado. `restore()` devolve o valor original usando
o writer registrado para aquele tipo de chave.
"""
from __future__ import annotations

import functools
import json
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any, Callable, Optional

Reader = Callable[[str], Any]
Writer = Callable[[str, Any], None]

SCHEMA = """
CREATE TABLE IF NOT EXISTS changes(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  module TEXT NOT NULL,
  key TEXT NOT NULL,
  original TEXT NOT NULL,
  new_value TEXT NOT NULL,
  requires_reboot INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'aplicada',   -- aplicada | restaurada | falha_restauracao
  restored_ts TEXT
)"""


def _sync(fn):
    @functools.wraps(fn)
    def wrapper(self, *a, **k):
        with self._lock:
            return fn(self, *a, **k)
    return wrapper


class RestoreManager:
    def __init__(self, db_path: str = ":memory:"):
        self._lock = threading.RLock()
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute(SCHEMA)
        self.db.commit()

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    @_sync
    def apply_change(self, module: str, key: str, new_value: Any, reader: Reader,
                     writer: Writer, requires_reboot: bool = False) -> int:
        original = reader(key)                       # 1) estado anterior
        cur = self.db.execute(                       # 2) registrar ANTES de escrever
            "INSERT INTO changes(ts,module,key,original,new_value,requires_reboot,status)"
            " VALUES(?,?,?,?,?,?,'pendente')",
            (self._now(), module, key, json.dumps(original), json.dumps(new_value), int(requires_reboot)))
        cid = cur.lastrowid
        self.db.commit()
        try:
            writer(key, new_value)                   # 3) aplicar
        except Exception:
            self.db.execute("UPDATE changes SET status='falha_aplicacao' WHERE id=?", (cid,))
            self.db.commit()
            raise
        self.db.execute("UPDATE changes SET status='aplicada' WHERE id=?", (cid,))
        self.db.commit()
        return cid

    @_sync
    def history(self, module: Optional[str] = None) -> list[dict]:
        q, args = "SELECT * FROM changes", ()
        if module:
            q, args = q + " WHERE module=?", (module,)
        return [dict(r) for r in self.db.execute(q + " ORDER BY id DESC", args)]

    @_sync
    def pending_reboot(self) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM changes WHERE requires_reboot=1 AND status='aplicada' ORDER BY id")]

    @_sync
    def restore(self, change_id: int, writer: Writer) -> bool:
        row = self.db.execute("SELECT * FROM changes WHERE id=?", (change_id,)).fetchone()
        if row is None or row["status"] != "aplicada":
            return False
        try:
            writer(row["key"], json.loads(row["original"]))
        except Exception:
            self.db.execute("UPDATE changes SET status='falha_restauracao' WHERE id=?", (change_id,))
            self.db.commit()
            return False
        self.db.execute("UPDATE changes SET status='restaurada', restored_ts=? WHERE id=?",
                        (self._now(), change_id))
        self.db.commit()
        return True

    @_sync
    def restore_all(self, writer: Writer) -> dict:
        """Restaura da mais nova para a mais antiga (ordem inversa de aplicação)."""
        ok = fail = 0
        for r in self.db.execute("SELECT id FROM changes WHERE status='aplicada' ORDER BY id DESC").fetchall():
            if self.restore(r["id"], writer):
                ok += 1
            else:
                fail += 1
        return {"restauradas": ok, "falhas": fail}
