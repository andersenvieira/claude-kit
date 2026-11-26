#!/usr/bin/env python3
"""Cérebro da VPS — Kanban: lê ESTADO_*.md, PLANO_*.md e sessoes.json (zero token) e monta as
5 colunas. Ver cerebro.py para a CLI completa."""
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from cerebro_config import config, fuso
from cerebro_grafo import _incidentes_decisoes, _norm, _rel_home, _tipo_itil

FUSO = fuso()


def monta_kanban(home=None, db=None):
    """Lê ESTADO_*.md, PLANO_*.md e sessoes.json (zero token) e monta as 5 colunas do Kanban."""
    home = Path(home or Path.home())
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("mapa", home / ".claude/bin/mapa.py")
        mod_mapa = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod_mapa)
        regs = mod_mapa.registros()
    except Exception:
        regs = []

    sess_por_estado = defaultdict(list)
    sess_arq = home / "docs/sessoes.json"
    if sess_arq.is_file():
        try:
            for s in json.loads(sess_arq.read_text(encoding="utf-8")):
                st = Path(s.get("estado") or "").stem
                if st:
                    sess_por_estado[st].append(s)
        except Exception:
            pass

    colunas = {
        "ideia": [],
        "planejado": [],
        "fazendo": [],
        "aguardando": [],
        "feito": [],
    }

    for r in regs:
        d = r.get("d") or {}
        if not d:
            continue
        stem = r["path"].stem
        status = d.get("status", "pausado")
        if status == "arquivado":
            continue
        resumo = d.get("resumo", "")
        ultimo = d.get("ultimo", "")
        urgencia = d.get("urgencia", "normal")
        prioridade = d.get("prioridade", "")
        proj = d.get("projeto", "GERAL")
        sess = sess_por_estado.get(stem, [])
        aberta = next((s for s in sess if s.get("sem_fechamento")), None)

        # Campo aguarda: explícito manda; sem campo, busca por palavra é só reserva.
        aguarda_campo = d.get("aguarda")
        aguarda_norm = _norm(aguarda_campo)
        aguarda_vazio = aguarda_campo is not None and aguarda_norm in ("", "nao", "não")
        aguarda_ativo = bool(aguarda_campo) and not aguarda_vazio

        # Classifica na coluna certa
        txt_comb = f"{resumo} {ultimo}".lower()
        if status == "fechado":
            col = "feito"
        elif aguarda_ativo:
            col = "aguardando"
        elif aguarda_campo is not None:
            # campo aguarda presente e vazio/nao: não cai em aguardando pela palavra
            col = "fazendo" if status == "aberto" else ("planejado" if any(k in txt_comb for k in ("plano", "fase", "proposta", "próximo", "proximo")) else "ideia")
        elif status == "aberto":
            if any(k in txt_comb for k in ("aguardando", "esperando", "confirmar", f"ok do {config()['aprovador']}", "falta senha")):
                col = "aguardando"
            else:
                col = "fazendo"
        else:  # pausado
            if any(k in txt_comb for k in ("aguardando", "esperando", "cliente", "terceiro", "passarelli", "leonardo")):
                col = "aguardando"
            elif any(k in txt_comb for k in ("plano", "fase", "proposta", "próximo", "proximo")):
                col = "planejado"
            else:
                col = "ideia"

        colunas[col].append({
            "id": stem,
            "assunto": d.get("assunto") or stem,
            "titulo": d.get("titulo") or d.get("assunto") or stem,
            "projeto": proj,
            "status": status,
            "urgencia": urgencia,
            "prioridade": prioridade,
            "atualizado": d.get("atualizado", ""),
            "resumo": resumo,
            "ultimo": ultimo,
            "arquivo": _rel_home(r["path"]),
            "sessao_aberta": {
                "fim": aberta.get("fim", ""),
                "pergunta": aberta.get("pergunta", ""),
                "retomar": aberta.get("retomar", ""),
            } if aberta else None,
            "tipo": _tipo_itil(d),
            "dono": d.get("dono") or "claude",
            "aprova": d.get("aprova") or config()["aprovador"],
            "aguarda": aguarda_campo if aguarda_ativo else "",
        })

    # Incidentes abertos de decisoes.db entram em "fazendo"
    for inc in _incidentes_decisoes(db=db):
        colunas["fazendo"].append(inc)

    # Ordena fazendo (incidentes primeiro, depois prioridade 1, urgência alta, mais recente)
    for k in colunas:
        colunas[k].sort(key=lambda c: (c.get("tipo") != "incidente", c.get("prioridade") != "1", c.get("urgencia") != "alta", c.get("atualizado", "") == "", c.get("id", "")))

    tipos = defaultdict(int)
    for cs in colunas.values():
        for c in cs:
            tipos[c.get("tipo", "requisicao")] += 1

    return {
        "gerado_em": datetime.now(FUSO).isoformat(timespec="seconds"),
        "resumo": {k: len(v) for k, v in colunas.items()},
        "tipos": dict(tipos),
        "colunas": colunas,
    }
