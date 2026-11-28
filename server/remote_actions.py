"""Ações remotas: SOMENTE esta lista fixa. Não existe execução de comando arbitrário.
Toda ação que altera o sistema passa pela confirmação no PC (confirm_cb) e pelo
RestoreManager. Sem confirm_cb, tudo que altera algo é negado.
"""
from __future__ import annotations

from typing import Callable, Optional

CHANGING = {
    "optimize": "Otimizar o PC (modo seguro)",
    "game_boost_on": "Ativar Game Boost",
    "game_boost_off": "Desativar Game Boost (restaurar ajustes temporários)",
    "clean": "Limpar arquivos temporários seguros",
    "restore_all": "Restaurar TODAS as configurações originais",
}
READONLY = {"diagnostic": "Executar diagnóstico", "monitor_start": "Iniciar monitoramento",
            "monitor_stop": "Parar monitoramento"}
ALLOWED = {**CHANGING, **READONLY}


class RemoteController:
    def __init__(self, ctx, confirm_cb: Optional[Callable[[str, str], bool]] = None):
        self.ctx, self.confirm_cb = ctx, confirm_cb

    def run(self, device: dict, action: str) -> dict:
        if action not in ALLOWED:
            return {"ok": False, "error": "Ação desconhecida ou não permitida."}
        if action in CHANGING:
            if not (self.confirm_cb and self.confirm_cb(device["name"], CHANGING[action])):
                return {"ok": False, "error": "Ação negada no computador."}
        try:
            return {"ok": True, "action": action, "result": getattr(self, "_" + action)()}
        except Exception as ex:
            return {"ok": False, "error": str(ex)}

    def _optimize(self):
        eng = self.ctx.engine
        eng.analyze()
        plan = eng.plan("segura")
        return eng.execute(plan, [a["id"] for a in plan])

    def _game_boost_on(self):
        return {"changes": self.ctx.game_boost_on()}

    def _game_boost_off(self):
        return {"restored": self.ctx.game_boost_off()}

    def _clean(self):
        c = self.ctx.cleaner
        scan = c.scan()
        return c.clean(scan, [r["id"] for r in scan["categories"] if r["selected_by_default"]])

    def _restore_all(self):
        return self.ctx.optimizer.restore_all()

    def _diagnostic(self):
        return self.ctx.engine.analyze()["analysis"]

    def _monitor_start(self):
        self.ctx.monitor.start()
        return {"running": True}

    def _monitor_stop(self):
        self.ctx.monitor.stop()
        return {"running": False}
