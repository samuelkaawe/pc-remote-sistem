"""Janela principal: barra lateral + páginas (10 itens do menu)."""
from PySide6.QtWidgets import QHBoxLayout, QListWidget, QMainWindow, QStackedWidget, QWidget

from ui.base import QSS, init_prompter
from ui.cleaner import CleanerPage
from ui.dashboard import DashboardPage
from ui.game_boost import GameBoostPage
from ui.hardware import HardwarePage
from ui.history import HistoryPage
from ui.live_monitor import LiveMonitorPage
from ui.mobile_connect import MobileConnectPage
from ui.process_manager import ProcessManagerPage
from ui.settings import SettingsPage
from ui.windows_boost import WindowsBoostPage


class MainWindow(QMainWindow):
    def __init__(self, ctx, server_factory):
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle("Smart PC Boost")
        self.resize(1180, 720)          # cabe em telas 1366x768
        self.setStyleSheet(QSS)
        init_prompter()
        mobile = MobileConnectPage(ctx, server_factory)
        self.mobile = mobile
        pages = [("Dashboard", DashboardPage(ctx, mobile.status_text)), ("Game Boost", GameBoostPage(ctx)),
                 ("Windows Boost", WindowsBoostPage(ctx)), ("Cleaner", CleanerPage(ctx)),
                 ("Process Manager", ProcessManagerPage(ctx)), ("Live Monitor", LiveMonitorPage(ctx)),
                 ("Hardware", HardwarePage(ctx)), ("Mobile Connect", mobile),
                 ("Histórico", HistoryPage(ctx)), ("Configurações", SettingsPage(ctx))]
        nav = QListWidget(); nav.setObjectName("nav")
        stack = QStackedWidget()
        for name, page in pages:
            nav.addItem(name); stack.addWidget(page)
        nav.currentRowChanged.connect(stack.setCurrentIndex)
        nav.setCurrentRow(0)
        root = QWidget(); lay = QHBoxLayout(root); lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(nav); lay.addWidget(stack, 1)
        self.setCentralWidget(root)

    def closeEvent(self, e):
        try:
            self.mobile.server.stop()
        finally:
            self.ctx.shutdown()          # restaura ajustes temporários do Game Boost
        super().closeEvent(e)
