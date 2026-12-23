#!/usr/bin/env python3
"""Guarda do fluxo de desenvolvimento (PreToolUse, matcher Bash).

PERGUNTA ao dono (botões na tela) antes de `git commit` e `git push` direto no branch main/master: o caminho
normal é branch, QA e pull request. Não injeta texto no contexto: só age quando bate. Corpo de heredoc é texto
(arquivo sendo escrito) e não conta, a não ser que vá para um shell (bash, sh, zsh, ssh).
Para não perguntar (ex.: repositório pessoal sem PR), só o dono, por VARIÁVEL DE AMBIENTE REAL do
processo do hook: abrir o Claude Code com `GUARDA_FLUXO=off claude` (vale só para essa sessão).
O texto do comando NÃO vale: quem o escreve é o modelo, então GUARDA_FLUXO=off escrito dentro do comando (inclusive com export ou env) continua perguntando.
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


_HEREDOC = re.compile(r"^(?P<cmd>[^\n]*)<<-?[ \t]*(?P<q>[\"']?)(?P<fim>\w+)(?P=q)(?P<resto>[^\n]*)\n"
                      r"(?P<corpo>.*?)^[ \t]*(?P=fim)[ \t]*$", re.MULTILINE | re.DOTALL)
_VAI_PARA_SHELL = re.compile(r"(?<![\w.-])(?:ba|z|da|k)?sh\b|(?<![\w.-])(?:ssh|eval|source)\b")


def sem_texto_de_heredoc(cmd):
    def corta(m):
        cabeca = m.group("cmd") + " " + m.group("resto")
        if _VAI_PARA_SHELL.search(cabeca) or (not m.group("q") and re.search(r"\$\(|`", m.group("corpo"))):
            return m.group(0)
        return cabeca
    return _HEREDOC.sub(corta, cmd)


def perguntar(motivo):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                             "permissionDecisionReason": "guarda-fluxo: " + motivo}}, ensure_ascii=False))


def main():
    dados = json.load(sys.stdin)
    if dados.get("tool_name") != "Bash":
        return
    cmd = (dados.get("tool_input") or {}).get("command", "")
    if os.environ.get("GUARDA_FLUXO") == "off":  # só ambiente real; nunca o texto do comando
        return
    for parte in re.split(r"&&|\|\||;|\n", sem_texto_de_heredoc(cmd)):
        parte = parte.strip()
        m_push = re.search(r"\bgit\b(?:\s+-C\s+\S+)?\s+push\b(.*)", parte)
        if m_push:
            alvo = m_push.group(1)
            if re.search(r"(?:^|\s|:)(?:main|master)\b", alvo):
                perguntar("push direto no main/master, sem pull request. Aprovar envia agora; o caminho normal é branch, QA e PR.")
                return
            if not re.search(r"\s[^-\s]\S*\s+\S", alvo) and branch_atual(dados.get("cwd")) in PROTEGIDOS:
                perguntar("push a partir do main/master. Aprovar envia agora; o caminho normal é branch (feat/... ou fix/...) e PR.")
                return
        if re.search(r"\bgit\b(?:\s+-C\s+\S+)?\s+commit\b", parte):
            mc = re.search(r"\bgit\s+-C\s+(\S+)", parte)
            if branch_atual(mc.group(1) if mc else dados.get("cwd")) in PROTEGIDOS:
                perguntar("commit direto no main/master. Aprovar grava agora; o caminho normal é criar um branch antes.")
                return


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # a guarda nunca pode travar a sessão por erro próprio
