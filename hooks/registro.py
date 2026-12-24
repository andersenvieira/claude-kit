#!/usr/bin/env python3
"""PostToolUse (Edit, Write, MultiEdit, NotebookEdit, Bash, PowerShell), StopFailure e SessionEnd: grava no diário do
projeto (kit/kit_diario.py) o que mudou, em que sessão. Roda em toda ferramenta: sai cedo e nunca atrapalha
(sem saída, sem erro, sempre código 0). `KIT_REGISTRO=0` desliga tudo.
- Edição: o projeto vem do caminho do arquivo. Bash e PowerShell: do caminho citado no comando ou da pasta da sessão.
  Só pastas de desenvolvimento; produção nunca é registrada.
- Grava `mudou` (até 5 arquivos e o total) quando a impressão do git mudou desde o último evento do projeto.
  Primeiro contato: guarda só a base (`base`); só uma edição de arquivo já grava `mudou`.
  Sem git ou git lento (prazo total de 0,5 s com a partida do Python e recuo de 5 min por projeto): só a edição grava, com o nome do arquivo.
- StopFailure e SessionEnd: gravam `parou` nos projetos em que a sessão mexeu (`mudou`) e não fechou; em erro de API
  também quando o último evento é um `pedido` sem resposta. Fim de sessão só com pedido ou base: nada.
Precisa da pasta kit/ do kit ao lado da pasta hooks/ (~/.claude/kit)."""
import json
import os
import re
import sys
import time
from pathlib import Path

for _f in (sys.stdin, sys.stdout):
    try:
        _f.reconfigure(encoding="utf-8")
    except Exception:
        pass

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "kit"))
EDITORES = ("Edit", "Write", "MultiEdit", "NotebookEdit")
COMANDOS = ("Bash", "PowerShell")
TRABALHO = ("comecou", "mudou")   # a sessão mexeu no projeto e ainda não fechou nem parou
FECHAM = ("fechou", "parou")
MAX_PROJETOS = 3
PRAZO_S = 0.45         # prazo total do git, somando todos os projetos (com a partida do Python fica abaixo de 0,5 s)
GIT_MINIMO = 0.15      # sobrou menos que isso: nem chama o git


def _real(caminho):
    return os.path.realpath(os.path.expanduser(str(caminho)))


def _dentro(caminho, pasta):
    return caminho == pasta or caminho.startswith(pasta + os.sep)


def projetos_tocados(dados, pastas):
    """[(pasta, arquivo ou None)]: projetos de desenvolvimento que a ferramenta tocou (até MAX_PROJETOS)."""
    entrada = dados.get("tool_input")
    if not isinstance(entrada, dict):
        return []
    reais = [(p, _real(p)) for p in pastas]
    if dados.get("tool_name") in EDITORES:
        arq = entrada.get("file_path") or entrada.get("notebook_path")
        if not isinstance(arq, str) or not os.path.isabs(os.path.expanduser(arq)):
            return []
        arq = _real(arq)
        donos = [(len(r), p, r) for p, r in reais if _dentro(arq, r)]
        if not donos:
            return []
        _, p, r = max(donos)
        return [(p, os.path.relpath(arq, r))]
    comando, achados = entrada.get("command"), []
    if isinstance(comando, str):
        from kit_projetos import curto
        for p, _ in reais:
            for forma in {str(p), curto(p)}:
                if forma in comando and re.search(re.escape(forma) + r"(?![\w.-])", comando):
                    achados.append((p, None))
                    break
    cwd = dados.get("cwd")
    if isinstance(cwd, str) and cwd:
        cwd = _real(cwd)
        donos = [(len(r), p) for p, r in reais if _dentro(cwd, r)]
        if donos and not any(p == max(donos)[1] for p, _ in achados):
            achados.append((max(donos)[1], None))
    return achados[:MAX_PROJETOS]


def registrar_mudanca(p, sessao, arquivo, ate):
    """`ate`: hora (time.monotonic) em que o prazo total do hook acaba; o git de cada projeto usa o que sobrou."""
    import kit_diario as d
    resta = ate - time.monotonic()
    imp = d.impressao(p, tempo=min(resta, d.TEMPO_GIT), projeto=p.name) if resta >= GIT_MINIMO else None
    editou = bool(arquivo) and d.conta_como_mudanca(arquivo)
    if imp is None:  # sem git, git lento, em recuo ou sem prazo: só a edição de arquivo deixa rastro
        if editou:
            d.registrar(p.name, "mudou", sessao, a=[arquivo])
        return
    ultima = d.ultima_impressao(p.name)
    if ultima is None:  # primeiro contato: o que está sujo já estava; só uma edição de arquivo prova mudança
        if editou and imp["n"] > 0:
            d.registrar(p.name, "mudou", sessao, n=imp["n"], a=imp["a"], i=imp["i"])
        else:
            d.registrar(p.name, "base", sessao, n=imp["n"], i=imp["i"])
        return
    if imp["i"] != ultima:
        d.registrar(p.name, "mudou", sessao, n=imp["n"], a=imp["a"], i=imp["i"])


def trabalho_aberto(eventos, erro):
    """A sessão mexeu no projeto (`mudou` ou `comecou`) depois do último `fechou` ou `parou`; ou, em erro de API, o
    último evento é um `pedido` sem resposta. Fim de sessão só com `pedido` ou `base`: nada ficou aberto."""
    resto = eventos
    for i, e in enumerate(eventos):
        if e["e"] in FECHAM:
            resto = eventos[i + 1:]
    return any(e["e"] in TRABALHO for e in resto) or (erro and bool(resto) and resto[-1]["e"] == "pedido")


def registrar_parada(dados, sessao):
    import kit_diario as d
    erro = dados.get("hook_event_name") == "StopFailure"
    motivo = dados.get("error") if erro else dados.get("reason")
    extra = {"m": motivo} if isinstance(motivo, str) and motivo else {}
    for projeto, eventos in d.eventos_da_sessao(sessao):
        if trabalho_aberto(eventos, erro):
            d.registrar(projeto, "parou", sessao, **extra)


def main():
    ate = time.monotonic() + PRAZO_S
    if os.environ.get("KIT_REGISTRO", "").strip() == "0":
        return
    dados = json.load(sys.stdin)
    if not isinstance(dados, dict):
        return
    sessao = dados.get("session_id")
    sessao = sessao if isinstance(sessao, str) else ""
    evento = dados.get("hook_event_name")
    if evento in ("StopFailure", "SessionEnd"):
        registrar_parada(dados, sessao)
    elif dados.get("tool_name") in EDITORES + COMANDOS:
        from kit_projetos import pastas_dev
        for p, arquivo in projetos_tocados(dados, pastas_dev()):
            registrar_mudanca(p, sessao, arquivo, ate)


try:
    main()
except BaseException:  # o hook nunca atrapalha a ferramenta
    pass
sys.exit(0)
