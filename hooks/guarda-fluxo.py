#!/usr/bin/env python3
"""Guarda do fluxo de desenvolvimento (PreToolUse, matcher Bash).

Barra `git commit` e `git push` direto no branch main/master, para o trabalho passar por
branch, QA e pull request. Não injeta texto no contexto: só age quando bate.
Para liberar (ex.: repositório pessoal sem PR), só o dono, por VARIÁVEL DE AMBIENTE REAL do
processo do hook: abrir o Claude Code com `GUARDA_FLUXO=off claude` (vale só para essa sessão).
O texto do comando NÃO vale: quem o escreve é o modelo, então GUARDA_FLUXO=off escrito dentro do comando (inclusive com export ou env) continua barrado.
"""
import json
import os
import re
import subprocess
import sys

PROTEGIDOS = {"main", "master"}

for _f in (sys.stdin, sys.stdout):
    try:
        _f.reconfigure(encoding="utf-8")
    except Exception:
        pass


def branch_atual(cwd):
    try:
        r = subprocess.run(["git", "-C", cwd or ".", "symbolic-ref", "--short", "-q", "HEAD"],
                           capture_output=True, text=True, timeout=5)
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def negar(motivo):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": motivo}}, ensure_ascii=False))


def main():
    dados = json.load(sys.stdin)
    if dados.get("tool_name") != "Bash":
        return
    cmd = (dados.get("tool_input") or {}).get("command", "")
    if os.environ.get("GUARDA_FLUXO") == "off":  # só ambiente real; nunca o texto do comando
        return
    for parte in re.split(r"&&|\|\||;|\n", cmd):
        parte = parte.strip()
        m_push = re.search(r"\bgit\b(?:\s+-C\s+\S+)?\s+push\b(.*)", parte)
        if m_push:
            alvo = m_push.group(1)
            if re.search(r"(?:^|\s|:)(?:main|master)\b", alvo):
                negar("Push direto no main/master. Fluxo do kit: branch, QA e pull request; quem publica é o devops.")
                return
            if not re.search(r"\s[^-\s]\S*\s+\S", alvo) and branch_atual(dados.get("cwd")) in PROTEGIDOS:
                negar("Push a partir do main/master. Crie um branch (feat/... ou fix/...) e abra um pull request.")
                return
        if re.search(r"\bgit\b(?:\s+-C\s+\S+)?\s+commit\b", parte):
            mc = re.search(r"\bgit\s+-C\s+(\S+)", parte)
            if branch_atual(mc.group(1) if mc else dados.get("cwd")) in PROTEGIDOS:
                negar("Commit direto no main/master. Crie um branch (feat/... ou fix/...) antes de commitar.")
                return


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # a guarda nunca pode travar a sessão por erro próprio
