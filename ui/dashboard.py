from __future__ import annotations

import time

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QGridLayout, QHBoxLayout, QLabel,
                               QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from core.hardware_detection import show
from ui.base import Card, fmt_bytes, page_header, run_async

MODES = {"Segura": "segura", "Personalizada": "personalizada", "Avançada": "avancada"}


class PlanDialog(QDialog):
    """Mostra o que será alterado; só o que for marcado é aplicado."""
    def __init__(self, actions, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Revisar alterações")
        self.resize(560, 420)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Marque o que você autoriza. Nada é aplicado sem essa confirmação."))
        self.boxes = {}
        inner = QWidget(); il = QVBoxLayout(inner)
        for a in actions:
            extra = f"  | risco: {a['risk']}" + ("  | exige reiniciar/relogar" if a["requires_reboot"] else "") + \
                    ("" if a["reversible"] else "  | NÃO reversível")
            cb = QCheckBox(f"{a['name']}{extra}")
            cb.setChecked(a["kind"] == "cleanup" or a["risk"] == "baixo")
            cb.setToolTip(a.get("benefit", ""))
            self.boxes[a["id"]] = cb
            il.addWidget(cb)
            sub = QLabel(f"    {a.get('benefit', '')}"); sub.setObjectName("muted"); il.addWidget(sub)
        il.addStretch()
        sc = QScrollArea(); sc.setWidgetResizable(True); sc.setWidget(inner)
        lay.addWidget(sc)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def authorized(self):
        return [k for k, b in self.boxes.items() if b.isChecked()]


class DashboardPage(QWidget):
    def __init__(self, ctx, mobile_status_fn):
        super().__init__()
        self.setObjectName("page")
        self.ctx, self.mobile_status_fn = ctx, mobile_status_fn
        lay = QVBoxLayout(self)
        lay.addWidget(page_header("Dashboard", "Visão geral do seu PC em tempo real."))
        grid = QGridLayout()
        self.cards = {k: Card(t) for k, t in (("cpu", "CPU"), ("gpu", "GPU"), ("ram", "RAM"), ("temp", "Temperaturas"),
                                              ("disk", "Armazenamento"), ("state", "Estado do PC"),
                                              ("last", "Última otimização"), ("mobile", "Servidor mobile"))}
        for i, c in enumerate(self.cards.values()):
            grid.addWidget(c, i // 4, i % 4)
        lay.addLayout(grid)
        row = QHBoxLayout()
        self.mode = QComboBox(); self.mode.addItems(MODES)
        self.btn = QPushButton("⚡ OTIMIZAR MEU PC"); self.btn.setObjectName("primary")
        self.btn.clicked.connect(self.start_optimize)
        row.addStretch(); row.addWidget(QLabel("Modo:")); row.addWidget(self.mode); row.addWidget(self.btn); row.addStretch()
        lay.addLayout(row)
        self.alerts = QLabel(""); self.alerts.setWordWrap(True)
        lay.addWidget(self.alerts); lay.addStretch()
        t = QTimer(self); t.timeout.connect(self.refresh); t.start(1000)
        self.refresh()

    def refresh(self):
        s = self.ctx.monitor.latest()
        if not s:
            return
        g = s["gpu"]
        self.cards["cpu"].set(show(None if s["cpu"]["percent"] is None else f"{s['cpu']['percent']:.0f}%"),
                              f"{show(s['cpu']['freq_mhz'])} MHz")
        self.cards["gpu"].set(show(None if g["percent"] is None else f"{g['percent']:.0f}%"), show(g["name"]))
        self.cards["ram"].set(f"{s['ram']['percent']:.0f}%", f"{s['ram']['used_gb']} / {s['ram']['total_gb']} GB")
        self.cards["temp"].set(f"CPU {show(s['cpu']['temp_c'])}", f"GPU {show(g['temp_c'])}")
        d = s["disk"]
        self.cards["disk"].set(f"{show(d['free_gb'])} GB livres", f"de {show(d['total_gb'])} GB")
        analysis = self.ctx.engine.last_analysis
        self.cards["state"].set("Alerta" if s["alerts"] else "OK",
                                (analysis or {}).get("profile", {}).get("tier", "Reanalise para classificar"))
        run = self.ctx.engine.last_run
        self.cards["last"].set(time.strftime("%d/%m %H:%M", time.localtime(run["ts"])) if run else "Nenhuma",
                               f"{len(run['applied'])} ajustes" if run else "")
        self.cards["mobile"].set(*self.mobile_status_fn())
        self.alerts.setText("\n".join("⚠ " + a for a in s["alerts"]))

    def start_optimize(self):
        self.btn.setEnabled(False); self.btn.setText("Analisando…")
        mode = MODES[self.mode.currentText()]

        def work():
            self.ctx.engine.analyze()
            return self.ctx.engine.plan(mode)
        run_async(work, self._plan_ready)

    def _plan_ready(self, plan, err):
        self._reset_btn()
        if err:
            return QMessageBox.warning(self, "Erro", f"Falha na análise: {err}")
        if not plan:
            return QMessageBox.information(self, "Nada a fazer", "Nenhuma otimização compatível e justificável foi encontrada.")
        dlg = PlanDialog(plan, self)
        if dlg.exec() != QDialog.Accepted:
            return
        auth = dlg.authorized()
        self.btn.setEnabled(False); self.btn.setText("Aplicando…")
        run_async(lambda: self.ctx.engine.execute(plan, auth), self._done)

    def _done(self, rep, err):
        self._reset_btn()
        if err:
            return QMessageBox.warning(self, "Erro", str(err))
        b, a, d = rep["before"], rep["after"], rep["delta"]
        lines = [f"Aplicados: {len(rep['applied'])} | Falhas: {len(rep['failed'])} | Ignorados: {len(rep['skipped'])}",
                 f"RAM em uso: {b['ram_used_gb']} → {a['ram_used_gb']} GB ({d['ram_used_gb']:+})",
                 f"Processos: {b['processes']} → {a['processes']}  |  CPU: {b['cpu_percent']}% → {a['cpu_percent']}%"]
        if rep["cleanup"]:
            lines.append(f"Espaço liberado: {fmt_bytes(rep['cleanup']['freed_bytes'])}")
        for f in rep["failed"]:
            lines.append(f"Falhou: {f['name']} — {f['error']}")
        if rep["needs_reboot"]:
            lines.append("Algumas alterações exigem reiniciar ou sair e entrar novamente.")
        lines.append(rep["note"])
        QMessageBox.information(self, "Relatório da otimização", "\n".join(lines))

    def _reset_btn(self):
        self.btn.setEnabled(True); self.btn.setText("⚡ OTIMIZAR MEU PC")
