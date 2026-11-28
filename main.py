"""Smart PC Boost — ponto de entrada. `--cli` mostra só o diagnóstico em texto."""
import ctypes
import json
import sys


def run_cli() -> int:
    from core import adaptive_engine, hardware_detection as hd
    snap = hd.collect_snapshot()
    res = adaptive_engine.analyze(snap)
    print("CPU:", hd.show(snap["cpu"]["name"]), "| RAM (GB):", hd.show(snap["ram"]["total_gb"]),
          "| GPU:", hd.show((snap["gpus"] or [{}])[0].get("name")), "| Perfil:", res["profile"]["tier"])
    with open("relatorio_smart_pc_boost.json", "w", encoding="utf-8") as f:
        json.dump({"snapshot": snap, "analise": res}, f, ensure_ascii=False, indent=2)
    print("Relatório salvo em relatorio_smart_pc_boost.json")
    return 0


def run_gui() -> int:
    from PySide6.QtWidgets import QApplication
    from core.context import AppContext
    from server.local_server import LocalServer
    from ui.main_window import MainWindow
    app = QApplication(sys.argv)
    ctx = AppContext()
    ctx.start_game_watcher()
    win = MainWindow(ctx, lambda approve_cb, confirm_cb: LocalServer(ctx, approve_cb=approve_cb, confirm_cb=confirm_cb))
    win.show()
    return app.exec()


if __name__ == "__main__":
    if "--cli" in sys.argv:
        raise SystemExit(run_cli())
    try:
        raise SystemExit(run_gui())
    except ImportError as ex:   # PySide6 ausente: avisa em vez de falhar em silêncio
        if sys.platform == "win32":
            ctypes.windll.user32.MessageBoxW(0, f"Dependência ausente: {ex}", "Smart PC Boost", 0x10)
        else:
            print("Dependência ausente:", ex)
        raise SystemExit(1)
