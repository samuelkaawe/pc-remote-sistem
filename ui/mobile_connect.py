"""MOBILE CONNECT: servidor local, QR Code, dispositivos, permissões, revogação."""
from PySide6.QtCore import QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QMessageBox, QPushButton, QTableWidgetItem, QVBoxLayout, QWidget)

from ui.base import ask_user_blocking, make_table, page_header


class MobileConnectPage(QWidget):
    def __init__(self, ctx, server_factory):
        super().__init__()
        self.setObjectName("page")
        self.ctx = ctx
        # Pareamento e ações remotas pedem confirmação NO PC (padrão: negar)
        self.server = server_factory(
            approve_cb=lambda name, ip: ask_user_blocking("Novo dispositivo", f"Permitir que \"{name}\" ({ip}) se conecte ao Smart PC Boost?"),
            confirm_cb=lambda name, action: ask_user_blocking("Ação remota", f"O dispositivo \"{name}\" pede para:\n\n{action}\n\nPermitir?"))
        lay = QVBoxLayout(self)
        lay.addWidget(page_header("Mobile Connect", "Servidor somente na rede local (Wi-Fi), com TLS e pareamento por QR Code. "
                                  "Nenhuma porta é aberta no roteador."))
        self.status = QLabel("Servidor parado"); self.status.setObjectName("value")
        lay.addWidget(self.status)
        self.addr = QLabel(""); self.addr.setObjectName("muted"); lay.addWidget(self.addr)
        row = QHBoxLayout()
        self.start_b = QPushButton("INICIAR SERVIDOR"); self.start_b.clicked.connect(self.start)
        self.stop_b = QPushButton("PARAR SERVIDOR"); self.stop_b.clicked.connect(self.stop)
        self.qr_b = QPushButton("Gerar QR Code de pareamento"); self.qr_b.clicked.connect(self.show_qr)
        for b in (self.start_b, self.stop_b, self.qr_b):
            row.addWidget(b)
        row.addStretch(); lay.addLayout(row)
        self.qr = QLabel(); lay.addWidget(self.qr)
        self.table = make_table(["ID", "Dispositivo", "IP", "Online", "Monitorar", "Controle remoto", "Expira (UTC)"])
        lay.addWidget(self.table)
        row2 = QHBoxLayout()
        self.ctl = QCheckBox("Permitir CONTROLE REMOTO para o dispositivo selecionado"); self.ctl.clicked.connect(self.toggle_control)
        rev = QPushButton("REVOGAR ACESSO"); rev.setObjectName("danger"); rev.clicked.connect(self.revoke)
        row2.addWidget(self.ctl); row2.addStretch(); row2.addWidget(rev)
        lay.addLayout(row2)
        self.table.itemSelectionChanged.connect(self.sel_changed)
        t = QTimer(self); t.timeout.connect(self.refresh); t.start(2000)

    def status_text(self):
        return ("Em execução" if self.server.running else "Parado",
                f"{len(self.server.devices.list())} dispositivo(s) pareado(s)")

    def start(self):
        try:
            self.server.start()
        except ImportError:
            QMessageBox.warning(self, "Servidor", "Faltam dependências (fastapi/uvicorn). Instale o requirements.txt.")
            return
        if self.server.error:
            QMessageBox.warning(self, "Servidor", f"Falha ao iniciar: {self.server.error}")
        self.refresh()

    def stop(self):
        self.server.stop(); self.qr.clear(); self.refresh()

    def show_qr(self):
        if not self.server.running:
            QMessageBox.information(self, "QR Code", "Inicie o servidor primeiro."); return
        try:
            pm = QPixmap(); pm.loadFromData(self.server.pairing_qr_png())
            self.qr.setPixmap(pm.scaled(260, 260))
        except Exception as ex:
            QMessageBox.warning(self, "QR Code", str(ex))

    def refresh(self):
        if self.server.running:
            from server.local_server import local_ip
            self.status.setText("Servidor em execução"); self.addr.setText(f"IP {local_ip()} · porta {self.server.port} · TLS (certificado local)")
        else:
            self.status.setText("Servidor parado"); self.addr.setText("")
        devs = self.server.devices.list()
        cur = self.selected_id()
        self.table.setRowCount(len(devs))
        import datetime
        for i, d in enumerate(devs):
            vals = (d["id"], d["name"] + (" (revogado)" if d["revoked"] else ""), d.get("last_ip") or "", "sim" if self.server.devices.is_online(d) else "não",
                    "sim" if d["perm_monitor"] else "não", "sim" if d["perm_control"] else "não",
                    datetime.datetime.utcfromtimestamp(d["expires"]).strftime("%Y-%m-%d %H:%M"))
            for j, v in enumerate(vals):
                self.table.setItem(i, j, QTableWidgetItem(str(v)))
            if d["id"] == cur:
                self.table.selectRow(i)

    def selected_id(self):
        r = self.table.currentRow()
        return int(self.table.item(r, 0).text()) if r >= 0 and self.table.item(r, 0) else None

    def sel_changed(self):
        did = self.selected_id()
        d = self.server.devices.get(did) if did else None
        self.ctl.setChecked(bool(d and d["perm_control"]))

    def toggle_control(self, checked):
        did = self.selected_id()
        if did is None:
            self.ctl.setChecked(False); return
        d = self.server.devices.get(did)
        self.server.devices.set_permissions(did, bool(d["perm_monitor"]), checked)

    def revoke(self):
        did = self.selected_id()
        if did is not None:
            self.server.devices.revoke(did); self.refresh()
