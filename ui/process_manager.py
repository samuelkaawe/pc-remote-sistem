from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QHBoxLayout, QLineEdit, QMessageBox, QPushButton, QTableWidgetItem, QVBoxLayout, QWidget)

from core.process_engine import terminate
from ui.base import fmt_bytes, make_table, page_header, run_async


class NumItem(QTableWidgetItem):
    def __init__(self, value, text):
        super().__init__(text)
        self.v = value if value is not None else -1

    def __lt__(self, other):
        return self.v < getattr(other, "v", 0)


class ProcessManagerPage(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.setObjectName("page")
        self.ctx, self.rows, self.busy = ctx, [], False
        lay = QVBoxLayout(self)
        lay.addWidget(page_header("Process Manager", "Processos Essenciais e de Sistema não podem ser encerrados. "
                                  "O encerramento sempre pede confirmação."))
        row = QHBoxLayout()
        self.search = QLineEdit(); self.search.setPlaceholderText("Pesquisar por nome ou PID…")
        self.search.textChanged.connect(self.render)
        self.kill = QPushButton("Encerrar selecionado"); self.kill.setObjectName("danger")
        self.kill.clicked.connect(self.terminate_selected)
        row.addWidget(self.search); row.addWidget(self.kill)
        lay.addLayout(row)
        self.table = make_table(["Nome", "PID", "CPU %", "RAM (MB)", "Disco/s", "Aplicativo", "Classe"])
        self.table.setSortingEnabled(True)
        lay.addWidget(self.table)
        t = QTimer(self); t.timeout.connect(self.refresh); t.start(3000)
        self.refresh()

    def refresh(self):
        if self.busy or not self.isVisible():
            return
        self.busy = True
        run_async(self.ctx.processes.sample, self._got)

    def _got(self, rows, err):
        self.busy = False
        if rows:
            self.rows = rows
            self.render()

    def render(self):
        q = self.search.text().strip().lower()
        rows = [r for r in self.rows if not q or q in (r["name"] or "").lower() or q == str(r["pid"])]
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            vals = [(r["name"], r["name"]), (r["pid"], str(r["pid"])), (r["cpu_percent"], f"{r['cpu_percent']}"),
                    (r["ram_mb"], str(r["ram_mb"])), (r["disk_bps"], fmt_bytes(r["disk_bps"]) if r["disk_bps"] is not None else "Não disponível"),
                    (r["app"], r["app"] or "Não disponível"), (r["class"], r["class"])]
            for j, (v, txt) in enumerate(vals):
                it = NumItem(v, txt) if j in (1, 2, 3, 4) else QTableWidgetItem(txt)
                it.setData(Qt.UserRole, r["pid"])
                self.table.setItem(i, j, it)
        self.table.setSortingEnabled(True)

    def terminate_selected(self):
        sel = self.table.selectedItems()
        if not sel:
            return
        pid = sel[0].data(Qt.UserRole)
        r = next((x for x in self.rows if x["pid"] == pid), None)
        if not r:
            return
        if QMessageBox.question(self, "Confirmar", f"Encerrar {r['name']} (PID {pid})?\nDados não salvos nele podem ser perdidos.") != QMessageBox.Yes:
            return
        res = terminate(pid, confirmed=True)
        QMessageBox.information(self, "Resultado", res["reason"])
        self.refresh()
