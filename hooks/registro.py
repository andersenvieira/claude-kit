#!/usr/bin/env python3
"""PostToolUse (Edit, Write, MultiEdit, NotebookEdit, Bash, PowerShell), StopFailure e SessionEnd: grava no diário do
projeto (kit/kit_diario.py) o que mudou, em que sessão. Roda em toda ferramenta: sai cedo e nunca atrapalha
(sem saída, sem erro, sempre código 0). `KIT_REGISTRO=0` desliga tudo.
- Edição: o projeto vem do caminho do arquivo. Bash e PowerShell: do caminho citado no comando ou da pasta da sessão.
  Só pastas de desenvolvimento; produção nunca é registrada.
- Grava `mudou` (até 5 arquivos e o total) quando a impressão do git mudou desde o último evento do projeto.
  Sem git ou git lento: só a edição de arquivo grava, com o nome do arquivo.
- StopFailure e SessionEnd: gravam `parou` nos projetos em que a sessão deixou trabalho aberto.
Precisa da pasta kit/ do kit ao lado da pasta hooks/ (~/.claude/kit)."""
import json
import os
import re
import sys
from pathlib import Path

for _f in (sys.stdin, sys.stdout):
    try:
        _f.reconfigure(encoding="utf-8")
    except Exception:
        pass

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "kit"))
EDITORES = ("Edit", "Write", "MultiEdit", "NotebookEdit")
COMANDOS = ("Bash", "PowerShell")
ABERTOS = ("pedido", "comecou", "mudou")   # último evento da sessão no projeto: ainda não fechou
MAX_PROJETOS = 3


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


def registrar_mudanca(p, sessao, arquivo):
    import kit_diario as d
    imp = d.impressao(p)
    if imp is None:  # sem git, pasta sem repositório ou git lento: só a edição de arquivo deixa rastro
        if arquivo:
            d.registrar(p.name, "mudou", sessao, a=[arquivo])
        return
    ultima = d.ultima_impressao(p.name)
    if imp["i"] == ultima or (ultima is None and imp["n"] == 0):
        return
    d.registrar(p.name, "mudou", sessao, n=imp["n"], a=imp["a"], i=imp["i"])


def registrar_parada(dados, sessao):
    import kit_diario as d
    motivo = dados.get("error") if dados.get("hook_event_name") == "StopFailure" else dados.get("reason")
    extra = {"m": motivo} if isinstance(motivo, str) and motivo else {}
    for projeto, ev in d.da_sessao(sessao):
        if ev["e"] in ABERTOS:
            d.registrar(projeto, "parou", sessao, **extra)


def main():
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
            registrar_mudanca(p, sessao, arquivo)


try:
    main()
except BaseException:  # o hook nunca atrapalha a ferramenta
    pass
sys.exit(0)
