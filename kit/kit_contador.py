#!/usr/bin/env python3
"""Contador de uso do roteiro: uma linha {data, tipo, palavra, projeto} por pedido com ação reconhecida.
NUNCA grava o texto do pedido nem o que foi digitado: a "palavra" é a palavra-chave FIXA da tabela do kit_rota
(ex.: "remov"), checada contra a lista branca PALAVRAS; o projeto é o nome da pasta, validado; mais a data.
Serve para ajustar os radicais do kit_rota com dado real (qual radical dispara mais).
Arquivo local 600 (pasta 700), caminho em KIT_ROTA_LOG (padrão ~/.claude/state/kit-rota.jsonl).
Retenção: linhas com mais de RETENCAO_DIAS (90) dias saem do arquivo; linha ilegível nunca é apagada.
Falha de escrita não levanta erro: o hook nunca atrapalha o pedido."""
import json
import os
import re
import secrets
from datetime import date, timedelta
from pathlib import Path

from kit_rota import PALAVRAS

# Portavel (Linux e Windows): no Windows nao existem O_NOFOLLOW, O_NONBLOCK, fchmod nem geteuid.
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_NONBLOCK = getattr(os, "O_NONBLOCK", 0)


def _sem_link(caminho):
    """Sem O_NOFOLLOW (Windows) a recusa de link simbolico e feita antes de abrir."""
    if not _NOFOLLOW and os.path.islink(caminho):
        raise OSError("link simbolico")


def _fchmod600(fd):
    if hasattr(os, "fchmod"):
        os.fchmod(fd, 0o600)


RETENCAO_DIAS = 90
RX_PROJETO = re.compile(r"[A-Za-z0-9_.-]{1,60}")


def caminho():
    return Path(os.environ.get("KIT_ROTA_LOG") or "~/.claude/state/kit-rota.jsonl").expanduser()


def _data(linha):
    try:
        return date.fromisoformat(json.loads(linha)["data"])
    except Exception:
        return None


def _podar(p, hoje):
    """Reescreve o arquivo (temporário 600 + os.replace) só se a 1ª linha já passou da retenção."""
    _sem_link(p)
    fd = os.open(p, os.O_RDONLY | _NOFOLLOW | _NONBLOCK)
    try:
        with os.fdopen(fd, encoding="utf-8", errors="replace") as f:
            linhas = f.read().splitlines()
    except Exception:
        return
    corte = hoje - timedelta(days=RETENCAO_DIAS)
    primeira = _data(linhas[0]) if linhas else None
    if primeira is None or primeira >= corte:
        return
    ficam = [l for l in linhas if (_data(l) is None or _data(l) >= corte)]
    tmp = p.with_name(f".{p.name}.{secrets.token_hex(6)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("".join(l + "\n" for l in ficam))
        os.replace(tmp, p)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def registrar(tipo, palavra, projeto, hoje=None, arquivo=None):
    """Grava 1 linha. Devolve True se gravou; False em qualquer falha (nunca levanta)."""
    try:
        if PALAVRAS.get(palavra) != tipo:   # lista branca: nada que o usuário digitou entra
            return False
        hoje = hoje or date.today()
        proj = projeto if isinstance(projeto, str) and RX_PROJETO.fullmatch(projeto) else "-"
        p = Path(arquivo) if arquivo else caminho()
        p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        linha = json.dumps({"data": hoje.isoformat(), "tipo": tipo, "palavra": palavra, "projeto": proj}, ensure_ascii=True) + "\n"
        _sem_link(p)
        fd = os.open(p, os.O_WRONLY | os.O_APPEND | os.O_CREAT | _NOFOLLOW, 0o600)
        try:
            _fchmod600(fd)
            os.write(fd, linha.encode("ascii"))
        finally:
            os.close(fd)
        try:
            _podar(p, hoje)
        except Exception:
            pass  # poda falhou: o registro já foi gravado
        return True
    except Exception:
        return False
