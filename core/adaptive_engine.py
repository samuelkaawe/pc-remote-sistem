"""ADAPTIVE OPTIMIZATION ENGINE — análise e recomendação (NÃO aplica nada).

Recebe o snapshot de hardware_detection.collect_snapshot() e devolve:
  - perfil/tier (heurística; ajustável manualmente)
  - alertas
  - recomendações com risco, benefício, compatibilidade, reversão e reinício
A aplicação real das recomendações é da Etapa 4 (PENDENTE) e deverá passar
pelo restore_manager antes de qualquer alteração.
"""
from __future__ import annotations

from typing import Any, Optional

TEMP_WARN_C = 85          # limite padrão de alerta (configurável)
WIN10_GAME_MODE_BUILD = 15063


def _rec(id_: str, name: str, status: str, why: str, *, mode: str = "segura",
         risk: str = "baixo", benefit: str = "", reversible: bool = True,
         reboot: bool = False, admin: bool = False) -> dict:
    # status: recomendado | preservar | nao_aplicavel | alerta
    return {"id": id_, "name": name, "status": status, "why": why, "mode": mode,
            "risk": risk, "benefit": benefit, "reversible": reversible,
            "requires_reboot": reboot, "requires_admin": admin,
            "implemented": False}  # PENDENTE até a Etapa 4


def _best_gpu(gpus: list[dict]) -> Optional[dict]:
    known = [g for g in gpus if g.get("vram_mb")]
    return max(known, key=lambda g: g["vram_mb"]) if known else (gpus[0] if gpus else None)


def _gpu_score(gpu: Optional[dict]) -> Optional[int]:
    if not gpu or not gpu.get("vram_mb"):
        return None
    v = gpu["vram_mb"]
    return 1 if v < 2048 else 2 if v < 4096 else 3 if v < 8192 else 4


def classify(snapshot: dict) -> dict:
    """Pontua RAM, threads, GPU e armazenamento. Não usa idade da CPU."""
    reasons: list[str] = []
    ram = (snapshot.get("ram") or {}).get("total_gb")
    threads = (snapshot.get("cpu") or {}).get("threads")
    gpu = _best_gpu(snapshot.get("gpus") or [])
    gscore = _gpu_score(gpu)
    kinds = [d.get("kind") for d in (snapshot.get("storage") or {}).get("disks", [])]

    score, known_parts = 0, 0
    if ram is not None:
        s = 0 if ram < 6 else 1 if ram < 12 else 2 if ram < 24 else 3
        score += s; known_parts += 1; reasons.append(f"RAM {ram} GB → {s}/3")
    if threads:
        s = 0 if threads <= 2 else 1 if threads <= 4 else 2 if threads <= 8 else 3
        score += s; known_parts += 1; reasons.append(f"{threads} threads → {s}/3")
    if gscore is not None:
        score += gscore; known_parts += 1; reasons.append(f"GPU {gpu['vram_mb']} MB VRAM → {gscore}/4")
    if kinds and any(kinds):
        s = 2 if ("nvme" in kinds or "ssd" in kinds) else 0
        score += s; known_parts += 1; reasons.append(f"armazenamento rápido → {s}/2")

    if known_parts < 2:
        return {"tier": "indeterminado", "score": score, "max_score": None,
                "reasons": reasons + ["dados insuficientes para classificar"]}

    max_score = (3 if ram is not None else 0) + (3 if threads else 0) \
        + (4 if gscore is not None else 0) + (2 if kinds and any(kinds) else 0)
    ratio = score / max_score
    tier = "baixo desempenho" if ratio < 0.4 else "intermediário" if ratio < 0.75 else "alto desempenho"
    # Alto desempenho exige GPU com >= 8 GB (ou GPU desconhecida não vira "alto").
    if tier == "alto desempenho" and (gscore is None or gscore < 4):
        tier = "intermediário"
        reasons.append("limitado a intermediário: GPU abaixo de 8 GB de VRAM (ou desconhecida)")
    gamer = bool(gscore and gscore >= 3 and (threads or 0) >= 6 and (ram or 0) >= 12)
    return {"tier": tier, "score": score, "max_score": max_score, "gamer": gamer, "reasons": reasons}


def analyze(snapshot: dict, temp_warn_c: int = TEMP_WARN_C) -> dict:
    ram = (snapshot.get("ram") or {}).get("total_gb")
    cpu = snapshot.get("cpu") or {}
    gpus = snapshot.get("gpus") or []
    disks = (snapshot.get("storage") or {}).get("disks", [])
    kinds = {d.get("kind") for d in disks}
    os_ = snapshot.get("os") or {}
    temps = snapshot.get("temperatures") or {}
    profile = classify(snapshot)
    recs: list[dict] = []
    alerts: list[str] = []

    # ---- Sempre seguro e aplicável
    recs.append(_rec("temp_cleanup", "Limpar arquivos temporários selecionados", "recomendado",
                     "Análise prévia obrigatória; nada pessoal é tocado.",
                     benefit="Espaço em disco", reversible=False))
    recs.append(_rec("startup_review", "Revisar aplicativos de inicialização", "recomendado",
                     "Você escolhe quais desativar; nada é desativado automaticamente.",
                     benefit="Boot mais leve e menos RAM ocupada"))

    # ---- RAM
    if ram is None:
        recs.append(_rec("ram_rules", "Ajustes por memória", "nao_aplicavel",
                         "Capacidade de RAM não disponível; nenhuma regra de RAM aplicada."))
    elif ram <= 4:
        recs.append(_rec("background_limit", "Reduzir tarefas em segundo plano", "recomendado",
                         f"{ram} GB de RAM: memória é o principal limite.",
                         mode="personalizada", benefit="Mais RAM livre"))
        recs.append(_rec("heavy_apps", "Identificar aplicativos pesados", "recomendado",
                         "Lista para decisão manual do usuário.", mode="personalizada"))
        recs.append(_rec("pagefile_keep", "Preservar arquivo de paginação", "preservar",
                         "Com pouca RAM, desativá-lo causa travamentos."))
    elif ram <= 8:
        recs.append(_rec("background_limit", "Reduzir consumo desnecessário em segundo plano", "recomendado",
                         f"{ram} GB de RAM.", mode="personalizada", benefit="Menos competição com jogos"))
        recs.append(_rec("game_blockers", "Identificar processos que prejudicam jogos", "recomendado",
                         "Apenas identificação; encerrar exige confirmação.", mode="personalizada"))
        recs.append(_rec("pagefile_keep", "Preservar arquivo de paginação", "preservar",
                         "Não desativar a paginação."))
    else:
        recs.append(_rec("no_mem_limits", "Sem limitações artificiais de memória", "preservar",
                         f"{ram} GB de RAM: restrições de memória não trariam benefício."))

    # ---- GPU / VRAM
    best = _best_gpu(gpus)
    if not best:
        recs.append(_rec("gpu_rules", "Recomendações gráficas", "nao_aplicavel",
                         "GPU não detectada; nenhuma recomendação gráfica."))
    elif best.get("vram_mb") and best["vram_mb"] <= 4096:
        gb = best["vram_mb"] / 1024
        recs.append(_rec("gfx_settings", "Configurações gráficas compatíveis com a VRAM", "recomendado",
                         f"{best.get('name')} com {gb:g} GB: texturas médias e resolução nativa "
                         "costumam respeitar o limite; sem prometer FPS.",
                         mode="personalizada", benefit="Evitar estouro de VRAM (engasgos)"))
        recs.append(_rec("upscaling_check", "Verificar upscaling realmente suportado", "recomendado",
                         "Só sugerir tecnologia compatível com a GPU e o driver detectados "
                         "(compatibilidade ainda NÃO verificada automaticamente).",
                         mode="personalizada"))

    # ---- CPU antiga / limitada
    if (cpu.get("threads") or 99) <= 4:
        recs.append(_rec("trim_tasks", "Priorizar redução de tarefas dispensáveis", "recomendado",
                         f"{cpu.get('threads')} threads: CPU limitada.", mode="personalizada"))

    # ---- Armazenamento
    if "hdd" in kinds:
        recs.append(_rec("hdd_care", "Evitar operações de disco desnecessárias", "recomendado",
                         "HDD tem tempo de resposta alto; evitar indexações/varreduras extras.",
                         mode="personalizada"))
    if kinds & {"ssd", "nvme"}:
        recs.append(_rec("trim_keep", "Preservar TRIM e a manutenção própria do SSD/NVMe", "preservar",
                         "Nunca desfragmentar SSD/NVMe nem desativar TRIM."))

    # ---- Windows
    build = os_.get("build")
    if os_.get("is_windows") and build:
        if build >= WIN10_GAME_MODE_BUILD:
            recs.append(_rec("game_mode", "Garantir Modo de Jogo do Windows ativo", "recomendado",
                             f"Build {build} suporta o recurso.", benefit="Prioridade do jogo em primeiro plano"))
        else:
            recs.append(_rec("game_mode", "Modo de Jogo do Windows", "nao_aplicavel",
                             f"Build {build} anterior à {WIN10_GAME_MODE_BUILD}."))
    if profile["tier"] == "baixo desempenho":
        recs.append(_rec("visual_effects", "Reduzir efeitos visuais e transparências", "recomendado",
                         "Hardware limitado.", mode="personalizada", benefit="Menos uso de CPU/GPU na interface"))

    # ---- Temperatura: só alertar, nunca mexer em energia/voltagem
    for label, key in (("CPU", "cpu_c"), ("GPU", "gpu_c")):
        t = temps.get(key)
        if t is None:
            continue
        if t >= temp_warn_c:
            alerts.append(f"Temperatura da {label} em {t} °C (limite {temp_warn_c} °C). "
                          "Verifique refrigeração; o app não altera limites de energia ou voltagem.")
    return {"profile": profile, "alerts": alerts, "recommendations": recs,
            "missing_data": [k for k, v in {"ram": ram, "cpu_threads": cpu.get("threads"),
                                            "gpu": best, "storage": disks or None,
                                            "temperatures": temps.get("cpu_c") or temps.get("gpu_c")}.items()
                             if v in (None, [], {})]}
