#!/usr/bin/env python3
"""PreToolUse (Bash e Edit|Write|MultiEdit|NotebookEdit): produção não se edita sem o dono ver.

A pasta de produção vem de ~/.config/kit/config.json ("prod"). Sem "prod", o hook não faz nada.
- Staging não pergunta (beta.8): dentro da pasta de produção, a subpasta de nível 1 chamada "staging", terminada em
  -staging / _staging / .staging, ou listada em "staging" do config, é ambiente de teste e passa livre. O caminho é
  resolvido antes (.. e links), então `meuapp-staging/../meuapp` e `meuapp-staging-velho` continuam perguntando.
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
# Depois do início do comando (ou de ; & | ( e quebra de linha) podem vir prefixos: sudo/env/time/nohup..., VAR=1 e caminho do binário.
# Opções com valor (-u user, -n 5, -s KILL), duração/número solto (timeout 5, nice 5) e `-o0` colado também são consumidas.
_OPCAO = (r"(?:-[uCgrpt]\s+\S+\s+|-\S+\s+(?:(?:\d+(?:\.\d+)?[smhd]?|[A-Z][A-Z0-9]+)\s+)?|\d+(?:\.\d+)?[smhd]?\s+)")
PREFIXOS = (r"(?:(?:sudo|env|time|nohup|nice|ionice|command|exec|xargs|setsid|timeout|stdbuf)\s+" + _OPCAO
            + r"*|[A-Za-z_]\w*=\S*\s+)*")
# Início do verbo: começo, ; & | ( quebra de linha, crase (`touch x`, $(touch x)) e sudo/xargs. `sh -c '...'` e `eval '...'` são
# tratados à parte (o texto de dentro é avaliado de novo), para `grep "rm" arquivo` não virar falso positivo.
RX_VERBO = re.compile(rf"(?:^|[;&|(\n`]|\bsudo\s+|\bxargs\s+)\s*{PREFIXOS}(?:\S*/)?(?:{VERBOS})\b")
SHELLS = ("sh", "bash", "zsh", "dash", "ksh", "ash")
RX_FIND = re.compile(rf"\bfind\b[^;&|\n]*(?:\s-delete\b|\s-(?:exec|execdir|ok|okdir)\s+(?:\S*/)?(?:{VERBOS})\b)")
RX_SED_I = re.compile(r"\b(?:sed|perl)\b[^;&|]*\s-\w*i")
RX_TAR_X = re.compile(r"\btar\b[^;&|]*\s-?\w*x")
RX_GIT = re.compile(r"\bgit\b(?:\s+-C\s+\S+)?\s+(?:checkout|switch|pull|merge|reset|clean|apply|am|stash|rebase|restore|rm|mv|cherry-pick|revert)\b")
RX_ARTISAN = re.compile(r"\bartisan\s+([\w:-]+)")
ARTISAN_LEITURA = {"route:list", "about", "list", "migrate:status", "--version", "env", "schedule:list",
                   "config:show", "queue:failed", "event:list", "model:show", "db:show", "db:table", "help"}
RX_REDIR = re.compile(r"(?<![0-9&])>{1,2}\s*([^\s;&|]+)|\b[0-9]>{1,2}\s*([^\s;&|&]+)")
RX_DEPLOY = re.compile(r"(?:^|[;&|]\s*|\s)(?:\S*/)?deploy\.sh\b")


SUFIXOS_STAGING = ("-staging", "_staging", ".staging")


def pasta_prod():
    try:
        from kit_projetos import config
        prod = (config().get("prod") or "").strip()
    except Exception:
        return None
    if not prod:
        return None
    return Path(prod).expanduser().resolve()


def nomes_de_staging():
    """Nomes de pasta de staging listados no config ("staging": ["nome", ...])."""
    try:
        from kit_projetos import config
        lista = config().get("staging")
    except Exception:
        return ()
    return tuple(x for x in lista if isinstance(x, str) and x.strip() and "/" not in x) if isinstance(lista, list) else ()


def e_staging(nome, extras=()):
    n = nome.lower()
    return n == "staging" or n.endswith(SUFIXOS_STAGING) or nome in extras


def em_producao(caminho, prod, base=None, extras=()):
    """True se o caminho (resolvido) está na produção e NÃO é uma pasta de staging dela."""
    try:
        p = Path(os.path.expanduser(str(caminho)))
        if not p.is_absolute():
            p = Path(base or os.getcwd()) / p
        rel = Path(os.path.normpath(str(p))).resolve().relative_to(prod)
    except (ValueError, OSError, RuntimeError):
        return False
    return not (rel.parts and e_staging(rel.parts[0], extras))


def caminhos_de_producao(cmd, prod):
    """Trechos do comando que citam a produção: por texto (inclusive --opcao=/var/www/x) e por argumento."""
    achados = set(re.findall(re.escape(str(prod)) + r"(?:/[^\s'\";&|)<>]*)?(?![\w.-])", cmd))
    achados.update(t for t in tokens(cmd) if t.startswith(("/", "~")))
    return achados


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
    if RX_VERBO.search(cmd) or RX_FIND.search(cmd) or RX_SED_I.search(cmd) or RX_TAR_X.search(cmd) or RX_GIT.search(cmd):
        return True
    for m in RX_ARTISAN.finditer(cmd):
        if m.group(1) not in ARTISAN_LEITURA:
            return True
    return False


# Programas que rodam o texto entre aspas como comando (su -c, ssh, watch...): ali o ">" entre aspas pode ser redirecionamento de verdade.
RX_RODA_TEXTO = re.compile(r"(?:^|[\s;&|(])(?:su|runuser|ssh|watch|parallel|script|flock|nsenter|doas|at|sg|eval|xargs|find|docker|podman|kubectl)\b"
                           r"|\s-[A-Za-z]*c\s")


def _sem_maior_entre_aspas(cmd):
    """O comando com o ">" que é só texto trocado por um espaço: dentro de aspas simples ("$e->id", "a >= b") ou de aspas duplas sem
    "$(" nem crase. Nada muda se o comando roda o texto como comando (su -c, ssh...). Aspas sem fechar: o resto vale como texto."""
    if ">" not in cmd or RX_RODA_TEXTO.search(cmd):
        return cmd
    saida, i, n = [], 0, len(cmd)
    while i < n:
        c = cmd[i]
        if c == "\\" and i + 1 < n:
            saida.append(cmd[i:i + 2])
            i += 2
            continue
        if c in "'\"":
            fim = i + 1
            while fim < n and cmd[fim] != c:
                fim += 2 if c == '"' and cmd[fim] == "\\" else 1
            texto = cmd[i + 1:fim]
            if c == "'" or ("$(" not in texto and "`" not in texto):
                texto = texto.replace(">", " ")
            saida.append(c + texto + (c if fim < n else ""))
            i = fim + 1
            continue
        saida.append(c)
        i += 1
    return "".join(saida)


def redirecoes(cmd):
    alvos = []
    for m in RX_REDIR.finditer(_sem_maior_entre_aspas(cmd)):
        alvo = (m.group(1) or m.group(2) or "").strip("'\"")
        if alvo and alvo != "/dev/null" and not alvo.startswith("&"):
            alvos.append(alvo)
    return alvos


def tokens(cmd):
    try:
        return shlex.split(cmd, comments=False, posix=True)
    except ValueError:
        return cmd.split()


RX_SEPARADOR = re.compile(r"&&|\|\||[;|&\n]")


def _trechos(cmd):
    """Divide em comandos nos separadores que ficam FORA de aspas (assim `bash -c 'a; b'` continua inteiro)."""
    trechos, ini, aspa, i, n = [], 0, "", 0, len(cmd)
    while i < n:
        c = cmd[i]
        if aspa:
            if c == "\\" and aspa == '"':
                i += 1
            elif c == aspa:
                aspa = ""
        elif c == "\\":
            i += 1
        elif c in "'\"":
            aspa = c
        elif c in ";&|\n":
            trechos.append(cmd[ini:i])
            ini = i + 1
        i += 1
    trechos.append(cmd[ini:])
    return trechos


def _texto_de_dentro(toks):
    """O script de `sh -c '...'` (e bash, zsh...) ou de `eval ...`, se o comando for um desses."""
    for i, t in enumerate(toks):
        nome = t.rsplit("/", 1)[-1]
        if nome == "eval" and i + 1 < len(toks):
            return " ".join(toks[i + 1:])
        if nome in SHELLS:
            for j in range(i + 1, len(toks) - 1):
                if re.fullmatch(r"-[A-Za-z]*c[A-Za-z]*", toks[j]):
                    return toks[j + 1]
    return None


def _candidatos(tok):
    """Pedaços de um argumento que podem ser caminho: ele todo e o valor de --opcao=valor."""
    if tok.startswith("-"):
        return [tok.split("=", 1)[1]] if "=" in tok else []
    if re.match(r"[A-Za-z_]\w*=", tok):  # of=../x (dd), VAR=caminho
        return [tok, tok.split("=", 1)[1]]
    return [tok]


def _novo_cwd(toks, base):
    """Pasta depois de um `cd` (relativo ao cwd do trecho). Sem destino claro (variável, crase, `-`), fica como estava."""
    if not toks or toks[0] not in ("cd", "pushd"):
        return base
    alvo = next((a for a in toks[1:] if not a.startswith("-")), "~")
    if re.search(r"[$`*?\[{]", alvo) or alvo == "-":
        return base
    try:
        return str(Path(os.path.normpath(os.path.join(base, os.path.expanduser(alvo)))).resolve())
    except (OSError, RuntimeError):
        return base


def avaliar_bash(cmd, cwd, prod, extras=()):
    """Resolve cada caminho (inclusive relativo e depois de `cd`) contra a pasta em que o trecho roda."""
    if not cmd.strip():
        return None
    base = os.path.abspath(os.path.expanduser(cwd or os.getcwd()))
    toca_prod = any(em_producao(c, prod, base, extras) for c in caminhos_de_producao(cmd, prod))
    cwd_prod = em_producao(base, prod, None, extras)
    if RX_DEPLOY.search(cmd) and not RX_VERBO.search(RX_DEPLOY.sub(" ", cmd)):
        return None  # publicar pelo deploy.sh é o caminho combinado
    for trecho in _trechos(cmd):
        for alvo in redirecoes(trecho):
            if em_producao(alvo, prod, base, extras):
                return "redireciona saída para um arquivo da produção"
        toks = tokens(trecho)
        dentro = _texto_de_dentro(toks)
        if dentro is not None and dentro.strip() != cmd.strip():
            motivo = avaliar_bash(dentro, base, prod, extras)
            if motivo:
                return motivo
        for tok in toks:
            if any(em_producao(c, prod, base, extras) for c in _candidatos(tok.strip("`()")) if c and not re.search(r"[$`]", c)):
                toca_prod = True
        base = _novo_cwd(toks, base)
        if em_producao(base, prod, None, extras):
            cwd_prod = True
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
        if alvo and em_producao(alvo, prod, cwd, nomes_de_staging()):
            motivo = f"{nome} em arquivo da produção ({alvo})"
    elif nome == "Bash":
        motivo = avaliar_bash(ti.get("command") or "", cwd, prod, nomes_de_staging())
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
