"""Configurações: limites de alerta, intervalo de monitoramento, jogos manuais."""
from PySide6.QtWidgets import (QDoubleSpinBox, QFormLayout, QHBoxLayout, QLineEdit, QMessageBox, QPushButton, QVBoxLayout, QWidget)

from core.alert_manager import DEFAULT_THRESHOLDS
from ui.base import page_header

LABELS = {"cpu_percent": "Alerta CPU (%)", "ram_percent": "Alerta RAM (%)", "gpu_percent": "Alerta GPU (%)",
          "temp_c": "Alerta temperatura (°C)", "disk_free_percent": "Disco livre mínimo (%)",
          "disk_free_gb": "Disco livre mínimo (GB)", "cooldown_s": "Intervalo entre alertas iguais (s)"}


class SettingsPage(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.setObjectName("page")
        self.ctx = ctx
        lay = QVBoxLayout(self)
        lay.addWidget(page_header("Configurações", "Os limites podem ser ajustados ao seu hardware."))
        form = QFormLayout()
        self.spins = {}
        for k in DEFAULT_THRESHOLDS:
            s = QDoubleSpinBox(); s.setRange(0, 100000); s.setValue(float(ctx.alerts.t[k]))
            self.spins[k] = s
            form.addRow(LABELS[k], s)
        self.interval = QDoubleSpinBox(); self.interval.setRange(1, 3); self.interval.setSingleStep(0.5)
        self.interval.setValue(float(ctx.settings.get("interval_s", 1.0)))
        form.addRow("Intervalo do monitor (1–3 s)", self.interval)
        self.game = QLineEdit(); self.game.setPlaceholderText("meujogo.exe")
        form.addRow("Adicionar jogo manualmente (.exe)", self.game)
        lay.addLayout(form)
        row = QHBoxLayout()
        b = QPushButton("Salvar"); b.clicked.connect(self.save)
        row.addWidget(b); row.addStretch()
        lay.addLayout(row); lay.addStretch()

    def save(self):
        for k, s in self.spins.items():
            self.ctx.alerts.set_threshold(k, s.value())
        self.ctx.settings["interval_s"] = self.interval.value()
        self.ctx.monitor.interval = self.interval.value()
        exe = self.game.text().strip()
        if exe:
            self.ctx.games.add_game(exe, exe, "pesado")   # perfil "pesado" por padrão; ajuste na aba Game Boost
        self.ctx.save_settings()
        QMessageBox.information(self, "Configurações", "Configurações salvas.")
