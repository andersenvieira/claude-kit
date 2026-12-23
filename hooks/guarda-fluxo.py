#!/usr/bin/env python3
"""Guarda do fluxo de desenvolvimento (PreToolUse, matcher Bash).

PERGUNTA ao dono (botões na tela) antes de `git commit` e `git push` direto no branch main/master: o caminho
normal é branch, QA e pull request. Não injeta texto no contexto: só age quando bate. O corpo de um
heredoc que só grava um .md ou .txt (`cat > nota.md <<EOF`) é texto e não conta; em qualquer outro caso, conta.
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


# Só é texto o corpo de um `cat`/`tee` que grava num arquivo de nome fixo, sem cano, e que o resto do comando não cita.
_ALVO = r"[\"']?(?P<%s>[\w./~+-]*[\w+-])[\"']?"
_FIM = r"<<-?[ \t]*(?P<%s>[\"']?)(?P<%s>\w+)(?P=%s)"
_GRAVA = re.compile(r"(?:^|&&|;)[ \t]*(?:"
                    r"cat[ \t]*>{1,2}[ \t]*" + _ALVO % "a1" + r"[ \t]*" + _FIM % ("q1", "f1", "q1") +
                    r"|cat[ \t]+" + _FIM % ("q2", "f2", "q2") + r"[ \t]*>{1,2}[ \t]*" + _ALVO % "a2" +
                    r"|tee[ \t]+(?:-a[ \t]+)?" + _ALVO % "a3" + r"[ \t]*" + _FIM % ("q3", "f3", "q3") +
                    r"(?:[ \t]*>[ \t]*/dev/null)?)[ \t]*$")


def sem_texto_de_heredoc(cmd):
    """O comando sem o corpo dos heredocs que só viram arquivo. Na dúvida o corpo fica, e a guarda pergunta."""
    linhas, fora, alvos, n = cmd.split("\n"), [], [], 0
    while n < len(linhas):
        linha = linhas[n]
        fora.append(linha)
        n += 1
        m = _GRAVA.search(linha) if "<<" in linha and linha.count("<<") == 1 and len(linha) <= 2000 else None
        if not m or "#" in linha[:m.start() + 1]:  # depois de "#" é comentário: não há heredoc nenhum
            continue
        k = next(k for k in "123" if m.group("f" + k))
        if not m.group("a" + k).lower().endswith((".md", ".txt")):
            continue  # Makefile, script, gancho do git: outro comando pode rodar
        fim = next((j for j in range(n, len(linhas))
                    if (linhas[j].lstrip("\t") if "<<-" in linha else linhas[j]) == m.group("f" + k)), None)
        if fim is None:
            break  # sem fim: não há mais corpo a separar
        corpo = "\n".join(linhas[n:fim])
        if m.group("q" + k) or ("$(" not in corpo and "`" not in corpo):
            alvos.append(os.path.basename(m.group("a" + k)))
            n = fim + 1
    fora += linhas[n:]
    resto = "\n".join(fora)
    aspas_abertas = any(resto.count(q) % 2 for q in "\"'")
    return cmd if aspas_abertas or any(resto.count(alvo) > 1 for alvo in alvos) else resto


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
    motivos = []
    for parte in re.split(r"&&|\|\||;|\n", sem_texto_de_heredoc(cmd)):
        parte = parte.strip()
        m_push = re.search(r"\bgit\b(?:\s+-C\s+\S+)?\s+push\b(.*)", parte)
        if m_push:
            alvo = m_push.group(1)
            if re.search(r"(?:^|\s|:)(?:main|master)\b", alvo):
                motivos.append("push direto no main/master, sem pull request (ENVIA ao repositório remoto)")
            elif not re.search(r"\s[^-\s]\S*\s+\S", alvo) and branch_atual(dados.get("cwd")) in PROTEGIDOS:
                motivos.append("push a partir do main/master (ENVIA ao repositório remoto)")
        if re.search(r"\bgit\b(?:\s+-C\s+\S+)?\s+commit\b", parte):
            mc = re.search(r"\bgit\s+-C\s+(\S+)", parte)
            if branch_atual(mc.group(1) if mc else dados.get("cwd")) in PROTEGIDOS:
                motivos.append("commit direto no main/master")
    if motivos:  # o comando inteiro roda com um clique: a pergunta cita tudo, com o envio primeiro
        motivos = sorted(dict.fromkeys(motivos), key=lambda m: "ENVIA" not in m)
        perguntar(" e ".join(motivos) + ". Aprovar roda o comando inteiro agora; o caminho normal é branch, QA e pull request.")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # a guarda nunca pode travar a sessão por erro próprio
