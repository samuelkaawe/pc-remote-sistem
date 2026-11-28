from __future__ import annotations

from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QMessageBox, QPushButton, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from core import windows_optimizer as wo
from ui.base import make_table, page_header

COLS = ["Nome", "Descrição", "Estado atual", "Benefício", "Risco", "Compatibilidade", "", ""]


class WindowsBoostPage(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.setObjectName("page")
        self.ctx = ctx
        lay = QVBoxLayout(self)
        lay.addWidget(page_header("Windows Boost", "Cada ajuste mostra risco e compatibilidade, é aplicado só quando você clica "
                                  "e pode ser restaurado. Defender, Firewall, Windows Update e serviços essenciais não são tocados."))
        row = QHBoxLayout()
        row.addWidget(QLabel("Modo:"))
        self.mode = QComboBox(); self.mode.addItems(["Seguro", "Avançado"])
        self.mode.currentIndexChanged.connect(self.reload)
        row.addWidget(self.mode); row.addStretch()
        lay.addLayout(row)
        self.table = make_table(COLS)
        lay.addWidget(self.table)
        self.reload()

    def tweaks(self):
        allowed = {"segura", "personalizada"} if self.mode.currentText() == "Seguro" else {"segura", "personalizada", "avancada"}
        return [t for t in wo.TWEAKS if t.mode in allowed]

    def reload(self):
        tw = self.tweaks()
        self.table.setRowCount(len(tw))
        for i, t in enumerate(tw):
            st = self.ctx.optimizer.state(t.id)
            estado = "Indisponível" if not st["compatible"] else ("Aplicado" if st["applied"] else "Não aplicado")
            compat = "Compatível" if st["compatible"] else st["reason"]
            for j, v in enumerate((t.name, t.description, estado, t.benefit, t.risk, compat)):
                self.table.setItem(i, j, QTableWidgetItem(v))
            ap, rs = QPushButton("Aplicar"), QPushButton("Restaurar")
            ap.setEnabled(st["compatible"] and not st["applied"])
            rs.setEnabled(st["compatible"])
            ap.clicked.connect(lambda _=False, tid=t.id: self.apply(tid))
            rs.clicked.connect(lambda _=False, tid=t.id: self.restore(tid))
            self.table.setCellWidget(i, 6, ap); self.table.setCellWidget(i, 7, rs)
        self.table.resizeColumnsToContents()

    def apply(self, tid: str):
        t = wo.BY_ID[tid]
        msg = f"{t.name}\n\nRisco: {t.risk}\nBenefício: {t.benefit}" + \
              ("\n\nExige reiniciar ou sair e entrar novamente." if t.requires_reboot else "")
        if QMessageBox.question(self, "Confirmar ajuste", msg + "\n\nAplicar?") != QMessageBox.Yes:
            return
        try:
            self.ctx.optimizer.apply(tid)
        except Exception as ex:
            QMessageBox.warning(self, "Falha", str(ex))
        self.reload()

    def restore(self, tid: str):
        n = self.ctx.optimizer.restore_tweak(tid)
        QMessageBox.information(self, "Restaurar", f"{n} alteração(ões) restaurada(s)." if n else "Nada para restaurar.")
        self.reload()
