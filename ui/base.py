"""Tema, widgets reutilizáveis e utilidades de thread para a interface PySide6."""
from __future__ import annotations

import threading
from collections import deque
from typing import Callable, Optional

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QFrame, QHeaderView, QLabel, QMessageBox, QTableWidget, QVBoxLayout, QWidget)

BG, CARD, TEXT, MUTED = "#0D1117", "#161B22", "#E6EDF3", "#8B949E"
BLUE, PURPLE, GREEN, RED = "#00D4FF", "#8B5CF6", "#39FF88", "#FF5C7A"

QSS = f"""
* {{ font-family: 'Segoe UI', sans-serif; font-size: 13px; color: {TEXT}; }}
QMainWindow, QWidget#page {{ background: {BG}; }}
QListWidget#nav {{ background: #0A0E14; border: none; padding: 8px; min-width: 170px; }}
QListWidget#nav::item {{ padding: 10px 12px; border-radius: 8px; color: {MUTED}; }}
QListWidget#nav::item:selected {{ background: {CARD}; color: {BLUE}; }}
QFrame#card {{ background: {CARD}; border: 1px solid #222A35; border-radius: 12px; }}
QLabel#title {{ font-size: 20px; font-weight: 600; }}
QLabel#value {{ font-size: 22px; font-weight: 600; color: {BLUE}; }}
QLabel#muted {{ color: {MUTED}; }}
QPushButton {{ background: {CARD}; border: 1px solid {PURPLE}; border-radius: 8px; padding: 8px 14px; }}
QPushButton:hover {{ background: #1F2630; border-color: {BLUE}; }}
QPushButton#primary {{ background: {PURPLE}; border: none; font-size: 18px; font-weight: 700; padding: 16px 28px; }}
QPushButton#primary:hover {{ background: {BLUE}; color: #001018; }}
QPushButton#danger {{ border-color: {RED}; }}
QTableWidget, QTextEdit, QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{ background: {CARD}; border: 1px solid #222A35;
  border-radius: 8px; gridline-color: #222A35; }}
QHeaderView::section {{ background: #0F141B; color: {MUTED}; border: none; padding: 6px; }}
QCheckBox {{ spacing: 8px; }}
"""


class Card(QFrame):
    def __init__(self, title: str, value: str = "—", sub: str = ""):
        super().__init__()
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        t = QLabel(title); t.setObjectName("muted")
        self.value = QLabel(value); self.value.setObjectName("value")
        self.sub = QLabel(sub); self.sub.setObjectName("muted"); self.sub.setWordWrap(True)
        for w in (t, self.value, self.sub):
            lay.addWidget(w)

    def set(self, value: str, sub: Optional[str] = None):
        self.value.setText(value)
        if sub is not None:
            self.sub.setText(sub)


class Sparkline(QWidget):
    def __init__(self, title: str, unit: str = "%", color: str = BLUE, maximum: Optional[float] = 100):
        super().__init__()
        self.title, self.unit, self.color, self.maximum = title, unit, QColor(color), maximum
        self.values: deque = deque(maxlen=120)
        self.setMinimumHeight(90)

    def set_values(self, vals):
        self.values = deque(vals, maxlen=120)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(CARD))
        p.setPen(QColor(MUTED))
        last = self.values[-1] if self.values and self.values[-1] is not None else None
        p.drawText(10, 18, f"{self.title}: " + ("Não disponível" if last is None else f"{last:.1f} {self.unit}"))
        vals = [v for v in self.values if v is not None]
        if len(vals) < 2:
            return
        top = self.maximum or max(max(vals), 1e-9)
        w, h = self.width() - 20, self.height() - 36
        path = QPainterPath()
        n = len(self.values)
        first = True
        for i, v in enumerate(self.values):
            if v is None:
                continue
            x, y = 10 + w * i / max(n - 1, 1), 28 + h * (1 - min(v / top, 1))
            path.moveTo(x, y) if first else path.lineTo(x, y)
            first = False
        p.setPen(QPen(self.color, 2))
        p.drawPath(path)


def make_table(headers: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
    t.horizontalHeader().setStretchLastSection(True)
    t.setSelectionBehavior(QTableWidget.SelectRows)
    t.setEditTriggers(QTableWidget.NoEditTriggers)
    t.verticalHeader().setVisible(False)
    return t


def page_header(text: str, sub: str = "") -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w); lay.setContentsMargins(0, 0, 0, 0)
    t = QLabel(text); t.setObjectName("title")
    lay.addWidget(t)
    if sub:
        s = QLabel(sub); s.setObjectName("muted"); s.setWordWrap(True)
        lay.addWidget(s)
    return w


def fmt_bytes(n: Optional[float]) -> str:
    if n is None:
        return "Não disponível"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024
    return str(n)


# ---- execução em segundo plano com retorno seguro na thread da interface
class _Bridge(QObject):
    sig = Signal(object, object, object)

    def __init__(self):
        super().__init__()
        self.sig.connect(self._on)

    def _on(self, cb, result, error):
        cb(result, error)


_bridge: Optional[_Bridge] = None


def run_async(fn: Callable, cb: Callable) -> None:
    global _bridge
    if _bridge is None:
        _bridge = _Bridge()

    def work():
        try:
            res, err = fn(), None
        except Exception as ex:   # noqa: BLE001
            res, err = None, ex
        _bridge.sig.emit(cb, res, err)
    threading.Thread(target=work, daemon=True).start()


# ---- perguntas ao usuário vindas de outras threads (servidor móvel)
class _Prompter(QObject):
    ask = Signal(str, str, object)

    def __init__(self):
        super().__init__()
        self.ask.connect(self._show)

    def _show(self, title, text, holder):
        r = QMessageBox.question(None, title, text, QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        holder["answer"] = r == QMessageBox.Yes
        holder["event"].set()


_prompter: Optional[_Prompter] = None


def init_prompter():
    global _prompter
    _prompter = _Prompter()


def ask_user_blocking(title: str, text: str, timeout_s: float = 60) -> bool:
    """Chamável de qualquer thread; mostra diálogo na interface. Timeout => NÃO."""
    if _prompter is None:
        return False
    holder = {"answer": False, "event": threading.Event()}
    _prompter.ask.emit(title, text, holder)
    return holder["event"].wait(timeout_s) and holder["answer"]
