#!/usr/bin/env python3
"""PreToolUse (Bash e Edit|Write|MultiEdit|NotebookEdit): produção não se edita sem o dono ver.

A pasta de produção vem de ~/.config/kit/config.json ("prod"). Sem "prod", o hook não faz nada.
- Edit/Write/NotebookEdit num arquivo dentro da produção: pergunta ao dono (não bloqueia, porque com o ok
  dele editar produção é permitido).
- Bash que grava na produção (rm, cp, mv, rsync, tee, >, sed -i, chmod, chown, git que muda arquivo,
  composer, npm, artisan que muda estado...), por caminho ou por `cd` para lá, ou com a sessão aberta lá:
  pergunta ao dono. Leitura (cat, grep, tail de log, git status/log/diff) passa.
- `deploy.sh` passa: é o caminho combinado para publicar (o devops já pede o ok ao resumo antes).
Vale mesmo em bypassPermissions. Só o Claude Code roda hooks: o Gemini não passa por aqui.
Nunca trava a sessão: qualquer erro, sai calado."""
import json
import os
import re
import shlex
import sys
from pathlib import Path

for _f in (sys.stdin, sys.stdout):
    try:
        _f.reconfigure(encoding="utf-8")
    except Exception:
        pass

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "kit"))

VERBOS = (r"rm|rmdir|mv|cp|rsync|install|ln|tee|truncate|touch|mkdir|chmod|chown|chgrp|dd|unzip|"
          r"patch|composer|npm|pnpm|yarn|npx")
RX_VERBO = re.compile(rf"(?:^|[;&|(]|\bsudo\s+|\bxargs\s+)\s*(?:{VERBOS})\b")
RX_SED_I = re.compile(r"\b(?:sed|perl)\b[^;&|]*\s-\w*i")
RX_TAR_X = re.compile(r"\btar\b[^;&|]*\s-?\w*x")
RX_GIT = re.compile(r"\bgit\b(?:\s+-C\s+\S+)?\s+(?:checkout|switch|pull|merge|reset|clean|apply|am|stash|rebase|restore|rm|mv|cherry-pick|revert)\b")
RX_ARTISAN = re.compile(r"\bartisan\s+([\w:-]+)")
ARTISAN_LEITURA = {"route:list", "about", "list", "migrate:status", "--version", "env", "schedule:list",
                   "config:show", "queue:failed", "event:list", "model:show", "db:show", "db:table", "help"}
RX_REDIR = re.compile(r"(?<![0-9&])>{1,2}\s*([^\s;&|]+)|\b[0-9]>{1,2}\s*([^\s;&|&]+)")
RX_DEPLOY = re.compile(r"(?:^|[;&|]\s*|\s)(?:\S*/)?deploy\.sh\b")


def pasta_prod():
    try:
        from kit_projetos import config
        prod = (config().get("prod") or "").strip()
    except Exception:
        return None
    if not prod:
        return None
    return Path(prod).expanduser().resolve()


def dentro(caminho, prod, base=None):
    try:
        p = Path(os.path.expanduser(str(caminho)))
        if not p.is_absolute():
            p = Path(base or os.getcwd()) / p
        Path(os.path.normpath(str(p))).resolve().relative_to(prod)
        return True
    except (ValueError, OSError, RuntimeError):
        return False


def grava(cmd):
    """O comando tem algum verbo que muda arquivo?"""
    if RX_VERBO.search(cmd) or RX_SED_I.search(cmd) or RX_TAR_X.search(cmd) or RX_GIT.search(cmd):
        return True
    for m in RX_ARTISAN.finditer(cmd):
        if m.group(1) not in ARTISAN_LEITURA:
            return True
    return False


def redirecoes(cmd):
    alvos = []
    for m in RX_REDIR.finditer(cmd):
        alvo = (m.group(1) or m.group(2) or "").strip("'\"")
        if alvo and alvo != "/dev/null" and not alvo.startswith("&"):
            alvos.append(alvo)
    return alvos


def tokens(cmd):
    try:
        return shlex.split(cmd, comments=False, posix=True)
    except ValueError:
        return cmd.split()


def avaliar_bash(cmd, cwd, prod):
    if not cmd.strip():
        return None
    p = str(prod)
    toca_prod = p in cmd or any(dentro(t, prod, cwd) for t in tokens(cmd) if t.startswith(("/", "~")))
    cwd_prod = bool(cwd) and dentro(cwd, prod)
    if RX_DEPLOY.search(cmd) and not RX_VERBO.search(RX_DEPLOY.sub(" ", cmd)):
        return None  # publicar pelo deploy.sh é o caminho combinado
    for alvo in redirecoes(cmd):
        if dentro(alvo, prod, cwd):
            return "redireciona saída para um arquivo da produção"
    if (toca_prod or cwd_prod) and grava(cmd):
        return "comando que grava na produção" + (" (sessão aberta na pasta de produção)" if cwd_prod and not toca_prod else "")
    return None


def main():
    try:
        dados = json.load(sys.stdin)
    except Exception:
        return
    prod = pasta_prod()
    if not prod:
        return
    nome = dados.get("tool_name")
    ti = dados.get("tool_input") or {}
    cwd = dados.get("cwd") or os.getcwd()
    motivo = None
    if nome in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        alvo = ti.get("file_path") or ti.get("notebook_path") or ""
        if alvo and dentro(alvo, prod, cwd):
            motivo = f"{nome} em arquivo da produção ({alvo})"
    elif nome == "Bash":
        motivo = avaliar_bash(ti.get("command") or "", cwd, prod)
    if motivo:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": "guarda-producao: " + motivo + ". Produção não se edita sem o ok do dono; "
                                        "o caminho normal é trabalhar em ~/dev e publicar pelo deploy.sh."}},
            ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
