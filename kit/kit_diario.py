#!/usr/bin/env python3
"""Diário por projeto (kit 4.1): uma linha JSON por evento em KIT_DIR/diario/<projeto>.jsonl (padrão
~/.claude/kit/diario), só acréscimo, arquivo 600 e pasta 700. Quem grava são hooks e comandos do kit, nunca o modelo.
O diário só explica o "quem e quando": o que manda na retomada é o disco (git e arquivos da frente).

  registrar(projeto, evento, sessao="", **campos)  grava uma linha; nunca levanta (devolve True ou False)
  ler(projeto)                                     eventos válidos, do mais antigo ao mais novo (linha quebrada some)
  impressao(pasta)                                 {"i", "n", "a"}: resumo do git status; None se não deu para calcular
  trecho(texto)                                    texto curto (até 160 caracteres) ou "[omitido]" se parecer segredo

Desliga tudo com KIT_REGISTRO=0. Python 3, só biblioteca padrão. O formato do Claude Code não entra aqui."""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

LIMITE_BYTES = 256 * 1024      # passou disso, o arquivo vira <nome>.1 (uma geração só)
LIMITE_TEXTO = 160             # pedido e motivo
LIMITE_CAMPO = 200             # qualquer outro texto
MAX_LISTA = 5
TEMPO_GIT = 2                  # segundos
LIMITE_ARQUIVOS = 2000
OMITIDO = "[omitido]"
RESERVADOS = ("q", "s", "e")
SEM_IMPRESSAO = ("docs/situacao.md", "docs/historico.md")   # atualizar o Falta não conta como mudança de código
PREFIXO_SEM_IMPRESSAO = "docs/frentes/"
RX_NOME = re.compile(r"[^A-Za-z0-9._-]")
_HOOKS = Path(__file__).resolve().parent.parent / "hooks"


def ligado():
    return os.environ.get("KIT_REGISTRO", "").strip() != "0"


def _ctx():
    """Base comum dos hooks (pasta do kit, pasta privada, filtro de segredo). Vem de ../hooks/kit_ctx.py."""
    if str(_HOOKS) not in sys.path:
        sys.path.insert(0, str(_HOOKS))
    import kit_ctx
    return kit_ctx


def pasta_do_diario():
    return _ctx().kit_dir() / "diario"


def _nome_do_arquivo(projeto):
    nome = RX_NOME.sub("_", str(projeto).strip()).lstrip(".")[:80]
    return (nome or "_") + ".jsonl"


def trecho(texto, limite=LIMITE_TEXTO):
    """Uma linha só, até `limite` caracteres; se parecer senha, token ou chave, só "[omitido]"."""
    t = " ".join(str(texto or "").split())
    if _ctx().linha_com_segredo(t):
        return OMITIDO
    if len(t) > limite:
        t = t[:limite - 1].rstrip() + "…"
    return OMITIDO if _ctx().linha_com_segredo(t) else t


def _valor(chave, v):
    """Valor seguro para o diário, ou None para descartar o campo."""
    if isinstance(v, bool) or v is None or isinstance(v, (int, float)):
        return v
    if isinstance(v, str):
        return trecho(v, LIMITE_TEXTO if chave in ("t", "m") else LIMITE_CAMPO)
    if isinstance(v, (list, tuple)):
        return [x for x in (_valor(chave, i) for i in list(v)[:MAX_LISTA]) if isinstance(x, (str, int, float, bool))]
    return None


def _girar(caminho):
    """Passou de LIMITE_BYTES: o arquivo vira .1 (a geração anterior se perde). Confere o tamanho de novo antes,
    para duas sessões não girarem o mesmo arquivo em seguida."""
    try:
        if os.stat(caminho).st_size < LIMITE_BYTES:
            return
        os.replace(caminho, str(caminho) + ".1")
    except OSError:
        pass


def registrar(projeto, evento, sessao="", **campos):
    """Acrescenta um evento ao diário do projeto. Devolve True se gravou. Nunca levanta: disco cheio, pasta sem
    permissão ou qualquer erro viram False, e quem chamou segue o trabalho."""
    try:
        if not ligado() or not isinstance(projeto, str) or not projeto.strip() or not isinstance(evento, str) \
                or not evento.strip():
            return False
        k = _ctx()
        reg = {"q": datetime.now().isoformat(timespec="seconds")}
        if k.sid_valido(sessao):
            reg["s"] = sessao
        reg["e"] = trecho(evento, 40)
        for chave, v in campos.items():
            if chave in RESERVADOS or not isinstance(chave, str):
                continue
            v = _valor(chave, v)
            if v is not None or campos[chave] is None:
                reg[chave] = v
        dados = (json.dumps(reg, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        pasta = pasta_do_diario()
        k.pasta_privada(pasta)
        caminho = pasta / _nome_do_arquivo(projeto)
        k._sem_link(caminho)
        if os.path.exists(caminho):
            _girar(caminho)
        fd = os.open(caminho, os.O_WRONLY | os.O_APPEND | os.O_CREAT | k._NOFOLLOW | k._NONBLOCK, 0o600)
        try:
            k._fchmod600(fd)
            return os.write(fd, dados) == len(dados)
        finally:
            os.close(fd)
    except Exception:
        return False


COMECO_DE_EVENTO = b'{"q":"'


def _evento(linha):
    try:
        ev = json.loads(linha.decode("utf-8"))
    except ValueError:  # linha quebrada ou bytes que não são texto
        return None
    ok = isinstance(ev, dict) and isinstance(ev.get("q"), str) and isinstance(ev.get("e"), str)
    return ev if ok else None


def _eventos_do_arquivo(caminho):
    out = []
    try:
        with open(caminho, "rb") as f:
            bruto = f.read(2 * LIMITE_BYTES)
    except OSError:
        return out
    for ln in bruto.split(b"\n"):
        ev = _evento(ln)
        if ev is None:
            # processo morto no meio da escrita deixa a linha sem quebra e o evento seguinte cola nela:
            # todo evento começa com {"q":" e o resto da linha ainda vale
            i = ln.find(COMECO_DE_EVENTO, 1)
            ev = _evento(ln[i:]) if i > 0 else None
        if ev is not None:
            out.append(ev)
    return out


def ler(projeto):
    """Eventos válidos do projeto: a geração antiga (.1) e depois a atual. Sem diário, lista vazia."""
    try:
        caminho = pasta_do_diario() / _nome_do_arquivo(projeto)
    except Exception:
        return []
    return _eventos_do_arquivo(str(caminho) + ".1") + _eventos_do_arquivo(caminho)


def ultima_impressao(projeto):
    """O "i" do último evento do projeto que tem impressão, ou None."""
    for ev in reversed(ler(projeto)):
        if "i" in ev:
            return ev["i"]
    return None


def da_sessao(sessao, dias=3):
    """[(projeto, último evento da sessão)] dos diários mexidos nos últimos `dias`, o mais recente primeiro."""
    achados = []
    try:
        limite = time.time() - dias * 86400
        for arq in pasta_do_diario().glob("*.jsonl"):
            if arq.stat().st_mtime < limite:
                continue
            meus = [e for e in _eventos_do_arquivo(arq) if e.get("s") == sessao]
            if meus:
                achados.append((arq.stem, meus[-1]))
    except Exception:
        pass
    return sorted(achados, key=lambda x: x[1]["q"], reverse=True)


def _arquivos_do_status(pasta, tempo):
    """Caminhos (relativos) do `git status`, sem renomeação dupla. None se o git falhou ou demorou."""
    try:
        r = subprocess.run(["git", "--no-optional-locks", "-C", str(pasta), "status", "--porcelain", "-z",
                            "--untracked-files=all"], capture_output=True, timeout=tempo, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    entradas, achados, i = r.stdout.split(b"\0"), [], 0
    while i < len(entradas):
        e = entradas[i]
        i += 1
        if len(e) < 4:
            continue
        if b"R" in e[:2] or b"C" in e[:2]:
            i += 1  # a entrada seguinte é o nome antigo
        achados.append(e[3:].decode("utf-8", "replace"))
    return achados


def impressao(pasta, tempo=TEMPO_GIT, limite=LIMITE_ARQUIVOS):
    """Resumo do que está mudado no git de `pasta`: {"i": hash curto, "n": total, "a": até 5 nomes (os mais recentes)}.
    Conta caminho, data e tamanho de cada arquivo do `git status`, então editar de novo um arquivo já modificado muda
    o "i". Fora: docs/situacao.md, docs/frentes/ e docs/historico.md (atualizar o Falta não é mudar código).
    None quando não dá para calcular (sem git, pasta sem repositório, git lento ou mais de `limite` arquivos)."""
    try:
        nomes = _arquivos_do_status(pasta, tempo)
        if nomes is None:
            return None
        nomes = [n for n in nomes if n not in SEM_IMPRESSAO and not n.startswith(PREFIXO_SEM_IMPRESSAO)]
        if len(nomes) > limite:
            return None
        marcas = []
        for n in nomes:
            try:
                st = os.lstat(os.path.join(pasta, n))
                marcas.append((n, st.st_mtime_ns, st.st_size))
            except OSError:
                marcas.append((n, -1, -1))  # apagado
        h = hashlib.sha256()
        for n, m, t in sorted(marcas):
            h.update(f"{n}\0{m}\0{t}\n".encode("utf-8", "replace"))
        recentes = [n for n, _, _ in sorted(marcas, key=lambda x: (-x[1], x[0]))][:MAX_LISTA]
        return {"i": h.hexdigest()[:8], "n": len(marcas), "a": recentes}
    except Exception:
        return None
