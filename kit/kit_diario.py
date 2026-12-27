#!/usr/bin/env python3
"""Diário por projeto (kit 4.1): uma linha JSON por evento em KIT_DIR/diario/<projeto>.jsonl (padrão
~/.claude/kit/diario), só acréscimo, arquivo 600 e pasta 700. Quem grava são hooks e comandos do kit, nunca o modelo.
O diário só explica o "quem e quando": o que manda na retomada é o disco (git e arquivos da frente).

  registrar(projeto, evento, sessao="", /, **campos)  grava uma linha; nunca levanta (devolve True ou False)
  ler(projeto)                                     eventos válidos, do mais antigo ao mais novo (linha quebrada some)
  impressao(pasta)                                 {"i", "n", "a"}: resumo do git status; None se não deu para calcular
  trecho(texto)                                    texto curto (até 160 caracteres) ou "[omitido]" se parecer segredo

Desliga tudo com KIT_REGISTRO=0. Python 3, só biblioteca padrão. O formato do Claude Code não entra aqui."""
import hashlib
import json
import math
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
RECUO_S = 300                  # git lento num projeto: não tenta de novo por 5 minutos
MAX_RECUOS = 50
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


# Só no diário (que guarda pouco texto): `key=` solto. A regra geral (kit_ctx.linha_com_segredo, também usada ao
# reinjetar o ESTADO) deixa passar `key=` porque código comum (Blade, JS, Python) o usa o tempo todo.
_CHAVE_SOLTA = re.compile(r"(?<![A-Za-z0-9])key\s*[=:]", re.I)


def _com_segredo(t):
    return _ctx().linha_com_segredo(t) or _CHAVE_SOLTA.search(t) is not None


def trecho(texto, limite=LIMITE_TEXTO):
    """Uma linha só, até `limite` caracteres; se parecer senha, token ou chave, só "[omitido]"."""
    t = " ".join(str(texto or "").split())
    if _com_segredo(t):
        return OMITIDO
    if len(t) > limite:
        t = t[:limite - 1].rstrip() + "…"
    return OMITIDO if _com_segredo(t) else t


def _valor(chave, v):
    """Valor seguro para o diário, ou None para descartar o campo."""
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, int):
        return v if abs(v) < 2 ** 63 else None   # inteiro gigante não vira linha enorme nem erro do json
    if isinstance(v, float):
        return v if math.isfinite(v) else None   # NaN e infinito não são JSON
    if isinstance(v, str):
        return trecho(v, LIMITE_TEXTO if chave in ("t", "m") else LIMITE_CAMPO)
    if isinstance(v, (list, tuple)):
        return [x for x in (_valor(chave, i) for i in list(v)[:MAX_LISTA]) if isinstance(x, (str, int, float, bool))]
    return None


TRAVA_VELHA_S = 10             # trava de um processo que morreu: passou disso, qualquer um pode apagar


def _girar(caminho):
    """Passou de LIMITE_BYTES: o arquivo vira .1 (a geração anterior se perde). A trava (arquivo criado com O_EXCL)
    deixa um só processo girar de cada vez; quem não consegue a trava segue gravando sem esperar. O tamanho é
    conferido de novo já com a trava, para quem chegou atrasado não girar o arquivo novo por cima do .1 recém-feito.
    Devolve False se o arquivo passou do dobro do limite e não deu para girar (o .1 virou pasta, por exemplo)."""
    caminho = str(caminho)
    trava = caminho + ".trava"
    try:
        if os.stat(caminho).st_size < LIMITE_BYTES:
            return True
        try:
            os.close(os.open(trava, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        except FileExistsError:
            try:
                if time.time() - os.stat(trava).st_mtime > TRAVA_VELHA_S:
                    os.unlink(trava)
            except OSError:
                pass
            return os.stat(caminho).st_size < 2 * LIMITE_BYTES
        try:
            if os.stat(caminho).st_size >= LIMITE_BYTES:
                os.replace(caminho, caminho + ".1")
        finally:
            try:
                os.unlink(trava)
            except OSError:
                pass
        return True
    except OSError:
        try:
            return os.stat(caminho).st_size < 2 * LIMITE_BYTES
        except OSError:
            return True


def registrar(projeto, evento, sessao="", /, **campos):
    """Acrescenta um evento ao diário do projeto. Projeto, evento e sessão só por posição: um campo pode ter esses
    nomes sem dar conflito. Devolve True se gravou. Nunca levanta: disco cheio, pasta sem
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
        if os.path.exists(caminho) and not _girar(caminho):
            return False  # não deu para girar e o arquivo já passou do dobro do limite: não cresce mais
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


def eventos_da_sessao(sessao, dias=3):
    """[(projeto, eventos da sessão)] dos diários mexidos nos últimos `dias`, o mais recente primeiro."""
    achados = []
    try:
        limite = time.time() - dias * 86400
        for arq in pasta_do_diario().glob("*.jsonl"):
            if arq.stat().st_mtime < limite:
                continue
            meus = [e for e in _eventos_do_arquivo(arq) if e.get("s") == sessao]
            if meus:
                achados.append((arq.stem, meus))
    except Exception:
        pass
    return sorted(achados, key=lambda x: x[1][-1]["q"], reverse=True)


def da_sessao(sessao, dias=3):
    """[(projeto, último evento da sessão)], o mais recente primeiro."""
    return [(projeto, evs[-1]) for projeto, evs in eventos_da_sessao(sessao, dias)]


class GitLento(Exception):
    pass


def _rodar_git(args, tempo, env=None):
    """Saída do git. Estourou o tempo: mata o git e os filhos dele (grupo próprio) e levanta GitLento, sem esperar o
    cano fechar (um filho solto manteria o `subprocess.run` preso até ele acabar)."""
    kw = {"start_new_session": True} if os.name == "posix" else {}
    proc = subprocess.Popen(["git", "--no-optional-locks", *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            stdin=subprocess.DEVNULL, env=env, **kw)
    try:
        saida, _ = proc.communicate(timeout=tempo)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, 9) if os.name == "posix" else proc.kill()
        except OSError:
            pass
        try:
            proc.communicate(timeout=0.2)
        except Exception:
            pass
        raise GitLento()
    return proc.returncode, saida


def _arquivos_do_status(pasta, tempo):
    """Caminhos do `git status` relativos à `pasta` (só o que está dentro dela, mesmo que ela seja uma subpasta do
    repositório), sem renomeação dupla. None se o git falhou; GitLento se demorou (`tempo` vale para as duas chamadas)."""
    fim = time.monotonic() + tempo
    try:
        codigo, saida = _rodar_git(["-C", str(pasta), "rev-parse", "--show-prefix"], tempo)
        if codigo != 0:
            return None
        prefixo = saida.decode("utf-8", "replace").strip()   # '' na raiz do repositório, 'apps/a/' numa subpasta
        codigo, saida = _rodar_git(["-C", str(pasta), "status", "--porcelain", "-z", "--untracked-files=all", "--", "."],
                                   max(0.05, fim - time.monotonic()))
    except OSError:
        return None
    if codigo != 0:
        return None
    entradas, achados, i = saida.split(b"\0"), [], 0
    while i < len(entradas):
        e = entradas[i]
        i += 1
        if len(e) < 4:
            continue
        if b"R" in e[:2] or b"C" in e[:2]:
            i += 1  # a entrada seguinte é o nome antigo
        nome = e[3:].decode("utf-8", "replace")
        if nome.startswith(prefixo):
            achados.append(nome[len(prefixo):])
    return achados


def conta_como_mudanca(relativo):
    """False para o que não é mudança de código: o Falta (situacao, historico e frentes)."""
    r = str(relativo).replace("\\", "/")
    return r not in SEM_IMPRESSAO and not r.startswith(PREFIXO_SEM_IMPRESSAO)


def _arquivo_recuo():
    return pasta_do_diario() / ".recuo.json"


def _recuos():
    try:
        with open(_arquivo_recuo(), encoding="utf-8") as f:
            dados = json.load(f)
        return {k: v for k, v in dados.items() if isinstance(k, str) and isinstance(v, (int, float))}
    except (OSError, ValueError, AttributeError):
        return {}


def em_recuo(projeto, agora=None):
    """True se o git deste projeto estourou o tempo há pouco (RECUO_S): nem tenta de novo até passar."""
    try:
        return _recuos().get(str(projeto), 0) > (time.time() if agora is None else agora)
    except Exception:
        return False


def marcar_recuo(projeto, agora=None):
    """Põe o projeto em recuo por RECUO_S. O arquivo guarda no máximo MAX_RECUOS projetos e só o que ainda vale."""
    try:
        agora = time.time() if agora is None else agora
        dados = {k: v for k, v in _recuos().items() if v > agora}
        dados[str(projeto)] = agora + RECUO_S
        for k in sorted(dados, key=dados.get)[:max(0, len(dados) - MAX_RECUOS)]:
            del dados[k]
        k = _ctx()
        pasta = pasta_do_diario()
        k.pasta_privada(pasta)
        tmp = pasta / f".recuo.{os.getpid()}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, json.dumps(dados).encode("utf-8"))
        finally:
            os.close(fd)
        os.replace(tmp, _arquivo_recuo())
    except Exception:
        pass


def impressao(pasta, tempo=TEMPO_GIT, limite=LIMITE_ARQUIVOS, projeto=None):
    """Resumo do que está mudado no git de `pasta`: {"i": hash curto, "n": total, "a": até 5 nomes (os mais recentes)}.
    Conta caminho, data e tamanho de cada arquivo do `git status`, então editar de novo um arquivo já modificado muda
    o "i". Fora: docs/situacao.md, docs/frentes/ e docs/historico.md (atualizar o Falta não é mudar código).
    None quando não dá para calcular (sem git, pasta sem repositório, git lento ou mais de `limite` arquivos).
    Com `projeto`: git que estoura o tempo põe o projeto em recuo (RECUO_S) e, em recuo, nem tenta."""
    try:
        if projeto is not None and em_recuo(projeto):
            return None
        try:
            nomes = _arquivos_do_status(pasta, tempo)
        except GitLento:
            if projeto is not None:
                marcar_recuo(projeto)
            return None
        if nomes is None:
            return None
        nomes = [n for n in nomes if conta_como_mudanca(n)]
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
