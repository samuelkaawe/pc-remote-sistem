from __future__ import annotations

import os

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton,
                               QTextEdit, QVBoxLayout, QWidget)

from core.game_detection import GAME_PROFILES, graphics_recommendation, screen_resolution
from core.process_engine import heavy_processes
from ui.base import make_table, page_header, run_async


class GameBoostPage(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.setObjectName("page")
        self.ctx = ctx
        lay = QVBoxLayout(self)
        lay.addWidget(page_header("Game Boost", "Detecta jogos, aplica ajustes temporários autorizados e restaura ao fechar. "
                                  "Nenhum processo é encerrado sem a sua confirmação."))
        self.status = QLabel(); lay.addWidget(self.status)
        row = QHBoxLayout()
        self.auto = QCheckBox("Modo automático (detectar jogos e aplicar perfil)")
        self.auto.setChecked(ctx.games.auto_mode)
        self.auto.toggled.connect(lambda v: setattr(ctx.games, "auto_mode", v))
        b_on, b_off, b_add = QPushButton("Ativar agora"), QPushButton("Desativar e restaurar"), QPushButton("Adicionar jogo…")
        b_on.clicked.connect(self.on); b_off.clicked.connect(self.off); b_add.clicked.connect(self.add_game)
        for w in (self.auto, b_on, b_off, b_add):
            row.addWidget(w)
        lay.addLayout(row)
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Perfil:"))
        self.profile = QComboBox()
        for k, v in GAME_PROFILES.items():
            self.profile.addItem(v, k)
        self.profile.currentIndexChanged.connect(self.show_tips)
        row2.addWidget(self.profile); row2.addStretch()
        lay.addLayout(row2)
        self.tips = QTextEdit(); self.tips.setReadOnly(True); self.tips.setMaximumHeight(150)
        lay.addWidget(self.tips)
        lay.addWidget(QLabel("Jogos detectados em execução:"))
        self.games = make_table(["Jogo", "Executável", "Perfil", "PID"]); self.games.setMaximumHeight(120)
        lay.addWidget(self.games)
        lay.addWidget(QLabel("Processos pesados que você pode encerrar manualmente (na aba Process Manager):"))
        self.heavy = make_table(["Nome", "RAM (MB)", "CPU %", "Classe"])
        lay.addWidget(self.heavy)
        t = QTimer(self); t.timeout.connect(self.refresh); t.start(3000)
        self.show_tips(); self.refresh()

    def show_tips(self):
        tips = graphics_recommendation(self.ctx.snapshot(), self.profile.currentData(), screen_resolution())
        self.tips.setPlainText("\n".join("• " + t for t in tips) +
                               "\n\nAs recomendações vêm do hardware detectado; nenhum ganho de FPS é prometido.")

    def refresh(self):
        a = self.ctx.games.active
        self.status.setText(f"Game Boost ATIVO: {a['name']}" if a else "Game Boost inativo")
        run_async(lambda: (self.ctx.games.running_games(), heavy_processes(self.ctx.processes.sample(), 8)), self._fill)

    def _fill(self, res, err):
        if err or not res:
            return
        games, heavy = res
        self.games.setRowCount(len(games))
        for i, g in enumerate(games):
            for j, v in enumerate((g["name"], g["exe"], g["profile"], g["pid"])):
                self.games.setItem(i, j, self._item(v))
        self.heavy.setRowCount(len(heavy))
        for i, h in enumerate(heavy):
            for j, v in enumerate((h["name"], h["ram_mb"], h["cpu_percent"], h["class"])):
                self.heavy.setItem(i, j, self._item(v))

    @staticmethod
    def _item(v):
        from PySide6.QtWidgets import QTableWidgetItem
        return QTableWidgetItem(str(v))

    def on(self):
        try:
            self.ctx.game_boost_on()
        except Exception as ex:
            QMessageBox.warning(self, "Game Boost", str(ex))
        self.refresh()

    def off(self):
        n = self.ctx.game_boost_off()
        QMessageBox.information(self, "Game Boost", f"{n} ajuste(s) restaurado(s).")
        self.refresh()

    def add_game(self):
        path, _ = QFileDialog.getOpenFileName(self, "Escolha o executável do jogo", "", "Executáveis (*.exe)")
        if path:
            exe = os.path.basename(path)
            self.ctx.games.add_game(exe, os.path.splitext(exe)[0], self.profile.currentData())
            QMessageBox.information(self, "Game Boost", f"{exe} adicionado com o perfil {self.profile.currentText()}.")
