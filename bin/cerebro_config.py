#!/usr/bin/env python3
"""Configuração do cérebro: ~/.config/cerebro/config.json (ou env CEREBRO_CONFIG), mesclado com os padrões."""
import json
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

# Canais que o roteador cerebro.py conhece (ver PLANO_ASSISTENTE_CANAL, tarefa T1).
# "web" tem navegador/link; vscode (padrão) mantém o formato de sempre; os demais
# (rdp/telegram/voz) não têm arquivo local útil no canal, então saem em texto puro.
CANAIS_COM_LINK = {"web"}
CANAIS_TEXTO_PURO = {"rdp", "telegram", "voz"}

CAMINHO_PADRAO = Path.home() / ".config/cerebro/config.json"

# Padrões neutros: nada desta máquina. Cada máquina grava o seu config.json com `cerebro.py iniciar`.
#   www          pasta-mãe dos sites em produção ("" = sem produção)
#   prod_extra   [[caminho, PROJETO], ...] fora de www
#   kit_prod     pasta publicada do kit ("" = nenhuma)
#   proxy_portas {"porta": "nome"}: proxy_pass para essa porta liga o vhost a prod:<nome>
#   painel_db    banco sqlite opcional (só leitura; ausente = sem incidentes no kanban)
#   fuso         ex. "America/Sao_Paulo" ("" = fuso da máquina)
#   aprovador    quem dá o ok nos cartões do kanban
PADRAO = {
    "painel_db": "~/.local/share/cerebro/painel.db",
    "var_dir": "~/.local/share",  # o grafo vai para <var_dir>/cerebro/
    "www": "",
    "docs_dir": "~/docs/cerebro",
    "prod_extra": [],
    "kit_prod": "",
    "proxy_portas": {},
    "fuso": "",
    "aprovador": "dono",
}


def caminho_config():
    return Path(os.environ.get("CEREBRO_CONFIG") or CAMINHO_PADRAO).expanduser()


def config():
    """Padrões de hoje mesclados com o config.json do usuário. Arquivo ausente = padrões, sem erro."""
    cfg = dict(PADRAO)
    try:
        dados = json.loads(caminho_config().read_text(encoding="utf-8"))
        if isinstance(dados, dict):
            cfg.update(dados)
    except (OSError, ValueError):
        pass
    cfg["painel_db"] = str(Path(cfg["painel_db"]).expanduser())
    return cfg


def fuso():
    """Fuso do config ("" = o da máquina)."""
    nome = config().get("fuso")
    return ZoneInfo(nome) if nome else datetime.now().astimezone().tzinfo
