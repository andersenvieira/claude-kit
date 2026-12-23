#!/usr/bin/env python3
"""UserPromptSubmit: barra a mensagem se a sessao ficou parada alem do prazo do
cache de prompt (~1 h) com contexto grande, porque a 1a mensagem reescreveria o cache inteiro.
Passa sem ruido em qualquer duvida. Limites por variavel de ambiente (padrao 55 min e 100.000 tokens);
valor invalido (nan, inf, texto, abaixo do piso) cai no padrao."""
import json
import math
import os
import re
import stat
import sys
import time
from datetime import datetime

# Portavel (Linux e Windows): no Windows nao existem O_NOFOLLOW, O_NONBLOCK, fchmod nem geteuid.
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_NONBLOCK = getattr(os, "O_NONBLOCK", 0)


def _sem_link(caminho):
    """Sem O_NOFOLLOW (Windows) a recusa de link simbolico e feita antes de abrir."""
    if not _NOFOLLOW and os.path.islink(caminho):
        raise OSError("link simbolico")


PADRAO_PAUSA_MIN, PISO_PAUSA_MIN = 55.0, 1.0
PADRAO_CTX_MIN, PISO_CTX_MIN = 100000.0, 1000.0
CAUDA = 3_000_000  # bytes lidos do fim do transcript
AUTOMATICO_INICIO = ("<agent-message", "<task-notification", "Another Claude session sent a message",
                     "[SYSTEM NOTIFICATION - NOT USER INPUT]", "Continue from where you left off")


def _numero(nome, padrao, piso):
    """Variavel de ambiente como numero finito >= piso; qualquer outra coisa devolve o padrao."""
    try:
        v = float(os.environ.get(nome, ""))
    except (TypeError, ValueError):
        return padrao
    return v if math.isfinite(v) and v >= piso else padrao


def limites():
    """(pausa em min, contexto em tokens) lidos do ambiente a cada chamada."""
    return _numero("FREIO_PAUSA_MIN", PADRAO_PAUSA_MIN, PISO_PAUSA_MIN), _numero("FREIO_CTX_MIN", PADRAO_CTX_MIN, PISO_CTX_MIN)


def ultima_resposta(linhas):
    """(epoch, contexto) da ultima resposta REAL do fio principal; None se nao achar.
    Ignora sidechain, erro de API/sintetica (aviso de limite de 5 h: model <synthetic>, tokens 0) e linha sem uso.
    Se um compact_boundary vier depois dessa resposta, o contexto e o postTokens dele."""
    pos = None
    for linha in reversed(linhas):
        if '"assistant"' not in linha and "compact_boundary" not in linha:
            continue
        try:
            m = json.loads(linha)
            if m.get("type") == "system" and m.get("subtype") == "compact_boundary":
                pt = (m.get("compactMetadata") or {}).get("postTokens")
                if pos is None and not m.get("isSidechain") and isinstance(pt, int) and not isinstance(pt, bool) and pt > 0:
                    pos = pt
                continue
            if m.get("type") != "assistant" or m.get("isSidechain") or not m.get("timestamp"):
                continue
            msg = m.get("message") or {}
            if m.get("isApiErrorMessage") or msg.get("model") == "<synthetic>":
                continue
            u = msg.get("usage")
            if not isinstance(u, dict):
                continue
            # chamada com advisor soma varias leituras no topo; o contexto real e a ultima iteracao 'message'
            its = [i for i in (u.get("iterations") or []) if isinstance(i, dict) and i.get("type") == "message"]
            u = its[-1] if its else u
            ctx = sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
            if ctx <= 0:
                continue
            ts = datetime.fromisoformat(m["timestamp"].replace("Z", "+00:00")).timestamp()
            return ts, (pos if pos is not None else ctx)
        except Exception:
            continue
    return None


def raizes():
    """Pastas permitidas para o transcript: ~/.claude/projects e, se CLAUDE_CONFIG_DIR for um caminho absoluto, <dir>/projects."""
    out = [os.path.realpath(os.path.expanduser("~/.claude/projects"))]
    cfg = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    if cfg and os.path.isabs(cfg):
        r = os.path.realpath(os.path.join(cfg, "projects"))
        if r not in out:
            out.append(r)
    return out


def caminho_valido(caminho):
    """Caminho real do transcript se for arquivo regular .jsonl sob uma raiz permitida; senao None."""
    if not isinstance(caminho, str) or not caminho:
        return None
    p = os.path.realpath(caminho)
    if not any(p.startswith(r + os.sep) for r in raizes()) or not p.endswith(".jsonl") or not os.path.isfile(p):
        return None
    return p


def ler_cauda(caminho):
    """Linhas (separadas so por \\n) dos ultimos CAUDA bytes do transcript; None se o caminho nao for valido.
    Abre sem seguir link e sem bloquear (FIFO trocado depois da checagem) e so le se, ja aberto, for arquivo regular."""
    p = caminho_valido(caminho)
    if p is None:
        return None
    try:
        _sem_link(p)
        fd = os.open(p, os.O_RDONLY | _NONBLOCK | _NOFOLLOW)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            os.close(fd)
            return None
        f = os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise
    with f:
        ini = max(0, st.st_size - CAUDA)
        f.seek(ini)
        partes = f.read(CAUDA).split(b"\n")
    if ini > 0:
        partes = partes[1:]  # a primeira pode ter sido cortada no meio
    return [x.decode("utf-8", errors="ignore") for x in partes]


def automatico(p):
    p = p.lstrip()
    return p.startswith(AUTOMATICO_INICIO) or "[Subagent hand-back]" in p[:400]


def _retomada(linhas):
    """Frase exata de retomada: o estado ja foi gravado pelo hook; so falta /clear e a frase."""
    try:
        sys.path.append(os.path.expanduser("~/.claude/hooks"))
        import kit_ctx as k
        achados = k.estados_da_sessao(linhas, ("Edit", "Write", "MultiEdit", "Bash", "Read"))[:3]
        temas = []
        for _, caminho in achados:
            nome = re.sub(r"^ESTADO[_-]?", "", os.path.splitext(os.path.basename(str(caminho)))[0])
            nome = re.sub(r"(?<=\d) (?=\d)", ".", re.sub(r"[_-]+", " ", nome).strip().lower())
            if nome and nome not in temas and re.fullmatch(r"[\w .]{1,40}", nome):
                temas.append(nome)
        if temas:
            frases = " ou ".join(f"'continuar {t}'" for t in temas)
            return "Para economizar: /clear e depois " + frases + ".\n"
    except Exception:
        pass
    return "Para economizar: /clear e depois 'continuar <tema>' (sem ESTADO ainda: peca antes 'salve o estado').\n"


def decidir(dados, agora=None, linhas=None, pausa_min=None, ctx_min=None):
    """Devolve o texto do bloqueio ou None (deixa passar)."""
    prompt = (dados.get("prompt") or "").strip()
    if (not prompt or re.match(r"/[\w:-]+(\s|$)", prompt) or automatico(prompt)
            or re.match(r"\W*seguir\b", prompt, re.I)):
        return None
    if linhas is None:
        linhas = ler_cauda(dados.get("transcript_path"))
        if linhas is None:
            return None
    r = ultima_resposta(linhas)
    if not r:
        return None
    lim_pausa, lim_ctx = limites()
    lim_pausa = lim_pausa if pausa_min is None else pausa_min
    lim_ctx = lim_ctx if ctx_min is None else ctx_min
    min_parado = ((agora or time.time()) - r[0]) / 60
    if min_parado <= lim_pausa or r[1] <= lim_ctx:
        return None
    h, m = divmod(int(min_parado), 60)
    return (f"[freio] Pausa de {h} h {m:02d} min, ~{r[1] // 1000} mil tokens de contexto.\n"
            + _retomada(linhas) +
            "Para seguir assim: comece com 'seguir:'.")


def main():
    try:
        dados = json.load(sys.stdin)
        if not isinstance(dados, dict) or not dados.get("transcript_path"):
            return
        txt = decidir(dados)
    except Exception:
        return  # o hook nunca derruba a sessao
    if txt:
        print(json.dumps({"decision": "block", "reason": txt}, ensure_ascii=False))


if __name__ == "__main__":
    main()
    sys.exit(0)
