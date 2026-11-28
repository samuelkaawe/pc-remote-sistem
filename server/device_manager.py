"""Dispositivos pareados. O token NUNCA é guardado em claro: só seu SHA-256."""
from __future__ import annotations

import functools
import sqlite3
import threading
import time
from typing import Optional

SCHEMA = """CREATE TABLE IF NOT EXISTS devices(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE,
  perm_monitor INTEGER NOT NULL DEFAULT 1, perm_control INTEGER NOT NULL DEFAULT 0,
  created REAL NOT NULL, expires REAL NOT NULL, last_seen REAL, last_ip TEXT, revoked INTEGER NOT NULL DEFAULT 0)"""


def _sync(fn):
    @functools.wraps(fn)
    def w(self, *a, **k):
        with self._lock:
            return fn(self, *a, **k)
    return w


class DeviceManager:
    def __init__(self, db_path: str = ":memory:", now=time.time):
        self._lock, self.now = threading.RLock(), now
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute(SCHEMA)
        self.db.commit()

    @_sync
    def add(self, name: str, token_hash: str, ttl_s: float, ip: str = "") -> int:
        n = self.now()
        cur = self.db.execute("INSERT INTO devices(name,token_hash,created,expires,last_ip) VALUES(?,?,?,?,?)",
                              (name[:60], token_hash, n, n + ttl_s, ip))
        self.db.commit()
        return cur.lastrowid

    @_sync
    def by_hash(self, token_hash: str) -> Optional[dict]:
        r = self.db.execute("SELECT * FROM devices WHERE token_hash=?", (token_hash,)).fetchone()
        return dict(r) if r else None

    @_sync
    def get(self, device_id: int) -> Optional[dict]:
        r = self.db.execute("SELECT * FROM devices WHERE id=?", (device_id,)).fetchone()
        return dict(r) if r else None

    @_sync
    def touch(self, device_id: int, ip: str = "") -> None:
        self.db.execute("UPDATE devices SET last_seen=?, last_ip=? WHERE id=?", (self.now(), ip, device_id))
        self.db.commit()

    @_sync
    def list(self) -> list[dict]:
        return [dict(r) for r in self.db.execute("SELECT * FROM devices WHERE revoked=0 ORDER BY id")]

    @_sync
    def set_permissions(self, device_id: int, monitor: bool, control: bool) -> None:
        self.db.execute("UPDATE devices SET perm_monitor=?, perm_control=? WHERE id=?",
                        (int(monitor), int(control), device_id))
        self.db.commit()

    @_sync
    def revoke(self, device_id: int) -> None:
        self.db.execute("UPDATE devices SET revoked=1 WHERE id=?", (device_id,))
        self.db.commit()

    @_sync
    def revoke_all(self) -> None:
        self.db.execute("UPDATE devices SET revoked=1")
        self.db.commit()

    def is_online(self, d: dict, window_s: float = 10) -> bool:
        return bool(d.get("last_seen")) and self.now() - d["last_seen"] <= window_s
