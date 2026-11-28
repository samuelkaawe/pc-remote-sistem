"""Histórico de alterações + restauração individual e total."""
from PySide6.QtWidgets import QHBoxLayout, QMessageBox, QPushButton, QTableWidgetItem, QVBoxLayout, QWidget

from ui.base import make_table, page_header


class HistoryPage(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.setObjectName("page")
        self.ctx = ctx
        lay = QVBoxLayout(self)
        lay.addWidget(page_header("Histórico", "Toda alteração guarda o valor original e pode ser revertida."))
        row = QHBoxLayout()
        b1 = QPushButton("Restaurar selecionada"); b1.clicked.connect(self.restore_one)
        b2 = QPushButton("RESTAURAR CONFIGURAÇÕES ORIGINAIS"); b2.setObjectName("danger"); b2.clicked.connect(self.restore_all)
        b3 = QPushButton("Atualizar"); b3.clicked.connect(self.refresh)
        for b in (b1, b2, b3):
            row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        self.note = page_header("", "")
        self.table = make_table(["#", "Data/hora (UTC)", "Módulo", "Chave", "Estado", "Reinício?"])
        lay.addWidget(self.table)
        self.refresh()

    def refresh(self):
        rows = self.ctx.restore.history()
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            vals = (r["id"], r["ts"], r["module"], r["key"], r["status"], "sim" if r["requires_reboot"] else "não")
            for j, v in enumerate(vals):
                self.table.setItem(i, j, QTableWidgetItem(str(v)))
        self.table.resizeColumnsToContents()

    def restore_one(self):
        r = self.table.currentRow()
        if r < 0:
            return
        cid = int(self.table.item(r, 0).text())
        ok = self.ctx.restore.restore(cid, self.ctx.optimizer.write_any)
        QMessageBox.information(self, "Restauração", "Restaurada." if ok else "Não foi possível restaurar (já restaurada ou falhou).")
        self.refresh()

    def restore_all(self):
        if QMessageBox.question(self, "Restaurar tudo", "Restaurar TODAS as alterações aplicadas por este programa?") != QMessageBox.Yes:
            return
        res = self.ctx.optimizer.restore_all()
        QMessageBox.information(self, "Restauração", str(res))
        self.refresh()
