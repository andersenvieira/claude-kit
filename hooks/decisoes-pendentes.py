#!/usr/bin/env python3
"""SessionStart: mostra em 1 bloco curto o que é vermelho no painel local de pendências (zero token de modelo).
Endereço: KIT_PAINEL_URL; senão "painel" do ~/.config/kit/config.json ("" desliga); senão a porta local padrão.
Dentro de subagente não faz nada. Sem painel, sem vermelho, entrada inválida ou erro: não mostra nada."""
import json
import os
import sys
import urllib.request
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI.parent / "kit"))
sys.path.insert(0, str(AQUI))
import kit_ctx as k

PADRAO_URL = "http://127.0.0.1:8790/api/pendencias"
LIMITE_RESPOSTA = 500_000
MAX_ITENS = 3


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


def main():
    k.preparar_saida()
    dados = k.ler_entrada()
    if dados is None or dados.get("agent_id"):
        return
    try:
        linhas = linhas_do_painel()
    except Exception:
        return  # painel fora do ar é o normal em máquina sem painel
    if not linhas:
        return
    linhas.append("Mostrar ao dono em 1 linha só se ele não pediu outra coisa urgente.")
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart",
                                             "additionalContext": "\n".join(linhas)}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
    sys.exit(0)
