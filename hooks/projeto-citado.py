#!/usr/bin/env python3
"""UserPromptSubmit: quando o pedido cita um projeto (nome da pasta ou apelido), acrescenta UMA linha
curta (até 350 caracteres) com onde ele fica, onde parou e onde está o "Falta" de uma frente.
Texto que não é do dono (mensagem de outro agente, aviso do sistema) não gera nada.
Não cita projeto nenhum: não acrescenta nada. Custo: zero token de modelo; só lê arquivos pequenos.
Precisa da pasta kit/ do kit ao lado da pasta hooks/ (~/.claude/kit)."""
import json
import sys
from pathlib import Path

for _f in (sys.stdin, sys.stdout):
    try:
        _f.reconfigure(encoding="utf-8")
    except Exception:
        pass

KIT = Path(__file__).resolve().parent.parent / "kit"
sys.path.insert(0, str(KIT))
MAX_PROJETOS = 3


def main():
    try:
        dados = json.load(sys.stdin)
        texto = (dados.get("prompt") or "").strip()
        if not texto or texto.startswith("/"):
            return
    except Exception:
        return  # o hook nunca atrapalha o pedido
    try:
        from kit_projetos import citados, fala_do_dono, linha_curta, projetos
        if not fala_do_dono(texto):
            return  # mensagem de outro agente ou do sistema: não cita projeto "pelo dono"
        achados, ambiguos = citados(texto, projetos())
        linhas = [f"[kit] '{a}' serve para {' e '.join(ns)}: pergunte qual antes de ler." for a, ns in ambiguos.items()]
        linhas += [linha_curta(p, fr) for p, fr in achados[:MAX_PROJETOS]]
    except Exception:
        return
    if not linhas:
        return
    linhas.append("[kit] Leia só as linhas indicadas (Read com offset e limit), não o arquivo inteiro.")
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                             "additionalContext": "\n".join(linhas)}}, ensure_ascii=False))


main()
sys.exit(0)
