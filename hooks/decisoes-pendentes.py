#!/usr/bin/env python3
"""SessionStart: mostra em poucas linhas o que é vermelho no painel local de pendências e as revisões vencidas
(zero token de modelo). Revisões: KIT_REVISOES ou ~/docs/REVISOES.md, 1 por linha
("AAAA-MM-DD | o que medir | comando ou pergunta | fonte"); só aparece a de data até hoje.
Endereço: KIT_PAINEL_URL; senão "painel" do ~/.config/kit/config.json ("" desliga); senão a porta local padrão.
Dentro de subagente não faz nada. Nada vermelho nem vencido, entrada inválida ou erro: não mostra nada."""
import json
import os
import re
import sys
import urllib.request
from datetime import date
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI.parent / "kit"))
sys.path.insert(0, str(AQUI))
import kit_ctx as k

PADRAO_URL = "http://127.0.0.1:8790/api/pendencias"
LIMITE_RESPOSTA = 500_000
MAX_ITENS = 3
# data no começo da linha (aceita "- " ou "| " antes); "feito ..." e o exemplo do cabeçalho não casam
REVISAO = re.compile(r"^\s*(?:[-*|]\s*)?(\d{4}-\d{2}-\d{2})\s*\|\s*([^|]*)")


def endereco():
    url = os.environ.get("KIT_PAINEL_URL", "").strip()
    if not url:
        from kit_projetos import config
        url = str(config().get("painel", PADRAO_URL) or "").strip()
    return url if url.lower().startswith(("http://", "https://")) else ""


def consultar(url):
    sem_proxy = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # o painel é local
    with sem_proxy.open(url, timeout=3) as r:
        return json.loads(r.read(LIMITE_RESPOSTA).decode("utf-8", errors="replace"))


def vermelhas(dados, campo):
    itens = dados.get(campo) if isinstance(dados, dict) else None
    if not isinstance(itens, list):
        return []
    return [x for x in itens if isinstance(x, dict) and x.get("gravidade") == "vermelho"]


def resumo(itens):
    """Texto do painel é dado: uma linha, curto e sem percentual."""
    partes = (f"#{x.get('id')} {' '.join(str(x.get('titulo') or '').split())[:45]}" for x in itens[:MAX_ITENS])
    return k.sem_pct("; ".join(partes))


def linhas_do_painel():
    url = endereco()
    if not url:
        return []
    dados = consultar(url)
    abertas = [x for x in vermelhas(dados, "decisoes") if x.get("status") in (None, "aberta")]
    aprovadas = vermelhas(dados, "aprovadas")
    linhas = []
    if aprovadas:
        linhas.append(f"Vermelho aprovado pelo dono e não executado ({len(aprovadas)}): {resumo(aprovadas)}")
    if abertas:
        linhas.append(f"Decisões vermelhas no painel ({len(abertas)}): {resumo(abertas)}")
    return linhas


def linhas_das_revisoes(hoje=None):
    v = os.environ.get("KIT_REVISOES", "").strip()
    arq = Path(os.path.expanduser(v)) if v else k.estado_dir() / "REVISOES.md"
    hoje = (hoje or date.today()).isoformat()
    achadas = [m for m in map(REVISAO.match, (k.ler_texto(arq) or "").splitlines()) if m and m.group(1) <= hoje]
    if not achadas:
        return []
    itens = "; ".join(f"{m.group(1)} {' '.join(m.group(2).split())[:60]}" for m in achadas[:MAX_ITENS])
    resto = f" (+{len(achadas) - MAX_ITENS})" if len(achadas) > MAX_ITENS else ""
    return [k.sem_pct(f"Revisões vencidas ({len(achadas)}) em {k.mostrar_caminho(arq)}: {itens}{resto}")]


def main():
    k.preparar_saida()
    dados = k.ler_entrada()
    if dados is None or dados.get("agent_id"):
        return
    linhas = []
    for fonte in (linhas_do_painel, linhas_das_revisoes):
        try:
            linhas += fonte()
        except Exception:
            pass  # painel fora do ar é o normal em máquina sem painel; uma fonte não derruba a outra
    if not linhas:
        return
    linhas.append("Mostrar ao dono em 1 linha só se ele não pediu outra coisa urgente.")
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart",
                                             "additionalContext": "\n".join(linhas)}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
    sys.exit(0)
