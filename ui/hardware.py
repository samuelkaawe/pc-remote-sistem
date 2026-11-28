"""Tela Hardware: mostra o snapshot real; dado ausente aparece como 'Não disponível'."""
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from core.hardware_detection import show
from ui.base import make_table, page_header, run_async


class HardwarePage(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.setObjectName("page")
        self.ctx = ctx
        lay = QVBoxLayout(self)
        lay.addWidget(page_header("Hardware", "Detecção automática (somente leitura)."))
        row = QHBoxLayout()
        self.btn = QPushButton("REANALISAR MEU PC")
        self.btn.clicked.connect(self.reanalyze)
        row.addWidget(self.btn); row.addStretch()
        lay.addLayout(row)
        self.table = make_table(["Componente", "Item", "Valor"])
        lay.addWidget(self.table)
        self.changes = None
        self.fill(ctx.snapshot())

    def rows(self, s: dict) -> list[tuple]:
        c, r, b, o = s["cpu"], s["ram"], s["board"], s["os"]
        out = [("CPU", "Modelo", c["name"]), ("CPU", "Fabricante", c["vendor"]),
               ("CPU", "Núcleos / threads", f"{show(c['cores'])} / {show(c['threads'])}"),
               ("CPU", "Frequência base (MHz)", c["base_mhz"]), ("CPU", "Cache L3 (KB)", c["l3_kb"]),
               ("RAM", "Total (GB)", r["total_gb"]), ("RAM", "Tipo", r["type"]),
               ("RAM", "Módulos", r["modules"]), ("RAM", "Frequência (MHz)", r["speed_mhz"])]
        for g in s["gpus"] or [{}]:
            out += [("GPU", "Modelo", g.get("name")), ("GPU", "VRAM (MB)", g.get("vram_mb")),
                    ("GPU", "Driver", g.get("driver_version"))]
        out += [("Placa-mãe", "Fabricante / modelo", f"{show(b['vendor'])} / {show(b['model'])}"),
                ("Placa-mãe", "BIOS", b["bios_version"]), ("Placa-mãe", "Modo de boot", b["boot_mode"]),
                ("Placa-mãe", "Chipset", b["chipset"])]
        for d in s["storage"]["disks"]:
            out.append(("Disco", d["name"] or "Disco", f"{show(d['kind'])} · {show(d['size_gb'])} GB · {show(d['health'])}"))
        v = s["storage"].get("system_volume")
        if v:
            out.append(("Disco", f"Volume {v['system_drive']}", f"{v['free_gb']} GB livres de {v['total_gb']} GB"))
        out += [("Windows", "Sistema", o["name"]), ("Windows", "Versão / build", f"{show(o['version'])} / {show(o['build'])}"),
                ("Windows", "Arquitetura", o["architecture"])]
        return out

    def fill(self, snap):
        rows = self.rows(snap)
        self.table.setRowCount(len(rows))
        from PySide6.QtWidgets import QTableWidgetItem
        for i, (a, b, c) in enumerate(rows):
            for j, v in enumerate((a, b, show(c))):
                self.table.setItem(i, j, QTableWidgetItem(str(v)))
        self.table.resizeColumnsToContents()

    def reanalyze(self):
        old = self.ctx.snapshot()
        self.btn.setEnabled(False)
        run_async(lambda: self.ctx.snapshot(force=True), lambda snap, err: self.done(old, snap, err))

    def done(self, old, snap, err):
        from PySide6.QtWidgets import QMessageBox
        self.btn.setEnabled(True)
        if err:
            QMessageBox.warning(self, "Reanálise", f"Falha: {err}")
            return
        self.fill(snap)
        diffs = [f"{k}" for k in ("cpu", "gpus", "ram", "storage", "os") if old.get(k) != snap.get(k)]
        QMessageBox.information(self, "Reanálise", "Mudanças detectadas em: " + ", ".join(diffs) + ". O perfil foi atualizado; "
                                "nenhuma alteração de alto risco foi aplicada." if diffs else "Nenhuma mudança de hardware detectada.")
