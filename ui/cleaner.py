from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QPushButton, QTableWidgetItem, QVBoxLayout, QWidget

from ui.base import fmt_bytes, make_table, page_header, run_async


class CleanerPage(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.setObjectName("page")
        self.ctx, self.scan = ctx, None
        lay = QVBoxLayout(self)
        lay.addWidget(page_header("Cleaner", "Primeiro analisa; depois você escolhe o que limpar. Documentos, fotos, vídeos, "
                                  "downloads, saves e pastas de jogos nunca são tocados."))
        row = QHBoxLayout()
        self.b_scan = QPushButton("Analisar"); self.b_clean = QPushButton("LIMPAR AGORA"); self.b_clean.setObjectName("primary")
        self.b_clean.setEnabled(False)
        self.b_scan.clicked.connect(self.analyze); self.b_clean.clicked.connect(self.clean)
        row.addWidget(self.b_scan); row.addWidget(self.b_clean); row.addStretch()
        lay.addLayout(row)
        self.summary = QLabel(""); lay.addWidget(self.summary)
        self.table = make_table(["Categoria", "Arquivos", "Espaço", "Autorização", "Descrição"])
        lay.addWidget(self.table)
        self.prot = QLabel(""); self.prot.setObjectName("muted"); lay.addWidget(self.prot)

    def analyze(self):
        self.b_scan.setEnabled(False); self.summary.setText("Analisando…")
        run_async(self.ctx.cleaner.scan, self._scanned)

    def _scanned(self, scan, err):
        self.b_scan.setEnabled(True)
        if err:
            self.summary.setText(f"Erro: {err}"); return
        self.scan = scan
        cats = scan["categories"]
        self.table.setRowCount(len(cats))
        for i, c in enumerate(cats):
            first = QTableWidgetItem(c["name"])
            first.setFlags(first.flags() | Qt.ItemIsUserCheckable)
            first.setCheckState(Qt.Checked if c["selected_by_default"] else Qt.Unchecked)
            first.setData(Qt.UserRole, c["id"])
            self.table.setItem(i, 0, first)
            for j, v in enumerate((c["files"], fmt_bytes(c["bytes"]), "Exige marcar" if c["requires_auth"] else "Não", c["description"]), 1):
                self.table.setItem(i, j, QTableWidgetItem(str(v)))
        self.table.resizeColumnsToContents()
        self.summary.setText(f"Selecionado por padrão: {scan['total_files']} arquivos, {fmt_bytes(scan['total_bytes'])} "
                             f"(itens que exigem autorização não entram na soma).")
        self.prot.setText(f"Arquivos protegidos ignorados: {len(scan['protected'])}")
        self.b_clean.setEnabled(True)

    def _checked(self):
        return [self.table.item(i, 0).data(Qt.UserRole) for i in range(self.table.rowCount())
                if self.table.item(i, 0).checkState() == Qt.Checked]

    def clean(self):
        sel = self._checked()
        if not sel:
            return
        auth = [c["id"] for c in self.scan["categories"] if c["requires_auth"] and c["id"] in sel]
        extra = "\n\nItens que exigem autorização marcados: " + ", ".join(auth) if auth else ""
        if QMessageBox.question(self, "Confirmar limpeza", "Apagar os arquivos selecionados? Esta ação não é reversível." + extra) != QMessageBox.Yes:
            return
        self.b_clean.setEnabled(False)
        run_async(lambda: self.ctx.cleaner.clean(self.scan, sel, auth), self._cleaned)

    def _cleaned(self, res, err):
        if err:
            return QMessageBox.warning(self, "Erro", str(err))
        QMessageBox.information(self, "Limpeza concluída",
                                f"Liberado: {fmt_bytes(res['freed_bytes'])}\nArquivos apagados: {res['deleted_files']}\n"
                                f"Em uso/sem permissão (mantidos): {res['error_count']}")
        self.analyze()
