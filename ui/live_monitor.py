"""Live Monitor: gráficos leves (um timer de 1 s lendo o Monitor compartilhado)."""
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QComboBox, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ui.base import GREEN, PURPLE, BLUE, RED, Sparkline, page_header

WINDOWS = {"Últimos 30 s": 30, "Últimos 5 min": 300, "Últimos 15 min": 900, "Sessão": None}


class LiveMonitorPage(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.setObjectName("page")
        self.ctx = ctx
        lay = QVBoxLayout(self)
        lay.addWidget(page_header("Live Monitor", "FPS aparece como 'Não disponível' sem fonte confiável."))
        row = QHBoxLayout()
        self.win = QComboBox(); self.win.addItems(WINDOWS)
        row.addWidget(QLabel("Janela:")); row.addWidget(self.win); row.addStretch()
        lay.addLayout(row)
        spec = [("CPU", "%", BLUE, 100, lambda s: s["cpu"]["percent"]),
                ("RAM", "%", PURPLE, 100, lambda s: s["ram"]["percent"]),
                ("GPU", "%", GREEN, 100, lambda s: s["gpu"]["percent"]),
                ("VRAM", "MB", GREEN, None, lambda s: s["gpu"]["vram_used_mb"]),
                ("Temp. CPU", "°C", RED, 110, lambda s: s["cpu"]["temp_c"]),
                ("Temp. GPU", "°C", RED, 110, lambda s: s["gpu"]["temp_c"]),
                ("Disco leitura", "B/s", BLUE, None, lambda s: s["disk"]["read_bps"]),
                ("Rede ↓", "B/s", PURPLE, None, lambda s: s["net"]["down_bps"]),
                ("FPS", "fps", GREEN, None, lambda s: s["fps"])]
        grid = QGridLayout()
        self.charts = []
        for i, (t, u, c, m, fn) in enumerate(spec):
            w = Sparkline(t, u, c, m)
            self.charts.append((w, fn))
            grid.addWidget(w, i // 3, i % 3)
        lay.addLayout(grid)
        t = QTimer(self); t.timeout.connect(self.refresh); t.start(1000)

    def refresh(self):
        if not self.isVisible():
            return                      # sem custo quando a aba não está aberta
        self.ctx.monitor.start()
        hist = self.ctx.monitor.history(WINDOWS[self.win.currentText()])
        for w, fn in self.charts:
            w.set_values([fn(s) for s in hist])
