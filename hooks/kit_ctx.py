"""Base comum dos hooks do controle de contexto (kit 4.0). Python 3, so biblioteca padrao, sem rede.
Tudo que o hook grava fica sob KIT_DIR (padrao ~/.claude/kit); os ESTADO sao lidos de KIT_ESTADO_DIR
(padrao ~/docs). Os dois podem ser trocados por variavel de ambiente (e os testes sempre trocam)."""
import json
import math
import os
import re
import stat
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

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


def _euid():
    return os.geteuid() if hasattr(os, "geteuid") else -1


CAUDA = 3_000_000  # bytes lidos do fim do transcript
EDITORES = ("Edit", "Write", "MultiEdit", "NotebookEdit")
LIMITE_STDIN = 1_000_000  # bytes lidos do stdin; acima disso o hook ignora a entrada
MAX_LINHA_REGEX = 2000  # linha maior e cortada antes de qualquer regex (ReDoS)
MAX_TEXTO_FERRAMENTA = 20000
LOG_MAX_BYTES = 100_000
SID_RE = re.compile(r"[A-Za-z0-9_-]{1,80}")
MID_RE = re.compile(r"[A-Za-z0-9_-]{1,100}")
ESTADO_NOME = re.compile(r"ESTADO_[A-Za-z0-9_\-]{1,100}\.md")
ESTADO_EM_TEXTO = re.compile(r"ESTADO_[A-Za-z0-9_\-]{1,100}\.md(?![\w\-]|\.[\w\-])")
RUIDO_DE_CAMINHO = ("/.claude/projects/", "/.claude/kit/", "/scratchpad/")
IDADE_MARCA_S = 30 * 86400


def preparar_saida():
    for f in (sys.stdin, sys.stdout):
        try:
            f.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def numero(nome, padrao, piso):
    """Variavel de ambiente como numero finito >= piso; qualquer outra coisa devolve o padrao."""
    try:
        v = float(os.environ.get(nome, ""))
    except (TypeError, ValueError):
        return padrao
    return v if math.isfinite(v) and v >= piso else padrao


def kit_dir():
    v = os.environ.get("KIT_DIR", "").strip()
    return Path(os.path.expanduser(v)) if v else Path(os.path.expanduser("~/.claude/kit"))


def estado_dir():
    v = os.environ.get("KIT_ESTADO_DIR", "").strip()
    return Path(os.path.expanduser(v)) if v else Path(os.path.expanduser("~/docs"))


def sid_valido(sid):
    return isinstance(sid, str) and SID_RE.fullmatch(sid) is not None


def mid_valido(mid):
    return isinstance(mid, str) and MID_RE.fullmatch(mid) is not None


def ler_entrada():
    """Dicionario lido do stdin ou None (vazio, invalido, nao-objeto, maior que LIMITE_STDIN)."""
    try:
        bruto = sys.stdin.buffer.read(LIMITE_STDIN + 1)
        if len(bruto) > LIMITE_STDIN:
            return None
        d = json.loads(bruto.decode("utf-8", errors="replace"))
    except Exception:
        return None
    return d if isinstance(d, dict) else None


# ------------------------------------------------------------------------------------------- transcript
def raizes():
    """Pastas permitidas para o transcript: ~/.claude/projects e, se CLAUDE_CONFIG_DIR for absoluto, <dir>/projects."""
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
    """Linhas dos ultimos CAUDA bytes do transcript; None se o caminho nao for valido.
    Abre sem seguir link e sem bloquear, e so le se, ja aberto, for arquivo regular."""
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


def _epoch(txt):
    return datetime.fromisoformat(txt.replace("Z", "+00:00")).timestamp()


def _inteiro_positivo(v):
    return isinstance(v, int) and not isinstance(v, bool) and v > 0


def eventos(linhas):
    """Lista em ordem do arquivo de ('msg', {id, ts, ctx, out, lido, grav}) e ('compact', post_tokens).
    Uma mesma message.id vem em varias linhas (uma por bloco): fica 1 so, a ultima versao, na posicao da ultima.
    Ignora sidechain, resposta sintetica/erro de API e linha sem uso."""
    vistos, ordem = {}, []
    for n, linha in enumerate(linhas):
        if '"assistant"' not in linha and "compact_boundary" not in linha:
            continue
        try:
            m = json.loads(linha)
            if not isinstance(m, dict) or m.get("isSidechain"):
                continue
            if m.get("type") == "system" and m.get("subtype") == "compact_boundary":
                pt = (m.get("compactMetadata") or {}).get("postTokens")
                if _inteiro_positivo(pt):
                    ordem.append(("compact", pt))
                continue
            if m.get("type") != "assistant" or not m.get("timestamp"):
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
            mid = msg.get("id") if isinstance(msg.get("id"), str) and msg.get("id") else None
            reg = {"id": mid, "ts": _epoch(m["timestamp"]), "ctx": ctx, "out": int(u.get("output_tokens") or 0),
                   "lido": int(u.get("cache_read_input_tokens") or 0),
                   "grav": int(u.get("cache_creation_input_tokens") or 0)}
        except Exception:
            continue
        chave = mid or ("sem-id", n)
        if chave in vistos:
            ordem[vistos[chave]] = None  # a versao antiga sai; a nova entra na posicao da ultima linha
        vistos[chave] = len(ordem)
        ordem.append(("msg", reg))
    return [e for e in ordem if e is not None]


def uso_por_mensagem(linhas):
    """Uma entrada por message.id (sem duplicar), em ordem."""
    return [e[1] for e in eventos(linhas) if e[0] == "msg"]


def ultimo_contexto(linhas):
    """(epoch da ultima resposta real, contexto em tokens, message.id) ou None.
    Se um compact_boundary vier depois da resposta, o contexto e o postTokens dele."""
    pos = None
    for tipo, v in reversed(eventos(linhas)):
        if tipo == "compact":
            if pos is None:
                pos = v
            continue
        return v["ts"], (pos if pos is not None else v["ctx"]), v["id"]
    return None


def _usos_de_ferramenta(linhas, nomes):
    """(epoch, nome, entrada) de cada tool_use cujo nome esta em nomes (qualquer fio, inclusive sidechain)."""
    for linha in linhas:
        if '"tool_use"' not in linha:
            continue
        try:
            m = json.loads(linha)
            if not isinstance(m, dict) or m.get("type") != "assistant" or not m.get("timestamp"):
                continue
            ts = _epoch(m["timestamp"])
            blocos = (m.get("message") or {}).get("content")
            if not isinstance(blocos, list):
                continue
        except Exception:
            continue
        for b in blocos:
            if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in nomes \
                    and isinstance(b.get("input"), dict):
                yield ts, b["name"], b["input"]


def edicoes(linhas):
    """[(epoch, caminho)] de cada Edit/Write/MultiEdit/NotebookEdit com caminho."""
    out = []
    for ts, _, entrada in _usos_de_ferramenta(linhas, EDITORES):
        p = entrada.get("file_path") or entrada.get("notebook_path")
        if isinstance(p, str) and p:
            out.append((ts, p))
    return out


def trabalho_relevante(caminho):
    """False para o proprio ESTADO e para pastas de ruido (transcript, kit, rascunho)."""
    if os.path.basename(caminho).startswith("ESTADO_"):
        return False
    return not any(r in caminho for r in RUIDO_DE_CAMINHO)


def estados_citados(linhas, ferramentas=("Edit", "Write", "MultiEdit", "Bash")):
    """Nomes ESTADO_*.md que a sessao escreveu (ou, com Read na lista, leu) segundo o transcript."""
    nomes = set()
    for _, _, entrada in _usos_de_ferramenta(linhas, tuple(ferramentas)):
        for campo in ("file_path", "command"):
            v = entrada.get(campo)
            if isinstance(v, str):  # so o comeco e o fim: um Write/heredoc gigante nao entra na regex
                nomes.update(ESTADO_EM_TEXTO.findall(v[:MAX_TEXTO_FERRAMENTA]))
                if len(v) > MAX_TEXTO_FERRAMENTA:
                    nomes.update(ESTADO_EM_TEXTO.findall(v[-2000:]))
    return nomes


# ------------------------------------------------------------------------------------------- ESTADO
def listar_estados():
    """[(mtime, Path)] dos ESTADO_*.md de KIT_ESTADO_DIR (arquivo regular, sem link), mais novo primeiro."""
    out = []
    try:
        with os.scandir(estado_dir()) as it:
            for e in it:
                try:
                    if ESTADO_NOME.fullmatch(e.name) and e.is_file(follow_symlinks=False):
                        out.append((e.stat(follow_symlinks=False).st_mtime, Path(e.path)))
                except OSError:
                    continue
    except OSError:
        return []
    return sorted(out, key=lambda x: (-x[0], str(x[1])))


def estados_da_sessao(linhas, ferramentas=("Edit", "Write", "MultiEdit", "Bash")):
    """[(mtime, Path)] dos ESTADO que a sessao citou e que existem, mais novo primeiro."""
    citados = estados_citados(linhas or [], ferramentas)
    return [x for x in listar_estados() if x[1].name in citados]


def ler_texto(caminho, limite=300_000):
    """Texto do arquivo regular (sem seguir link); None em erro."""
    try:
        _sem_link(caminho)
        fd = os.open(caminho, os.O_RDONLY | _NOFOLLOW | _NONBLOCK)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        with os.fdopen(fd, "rb", closefd=False) as f:
            return f.read(limite).decode("utf-8", errors="replace")
    finally:
        os.close(fd)


_FALTA_H = re.compile(r"^\s{0,3}(#{1,6})\s*falta\b", re.I)
_FALTA_NEGRITO = re.compile(r"^\s{0,3}\*\*\s*falta\b", re.I)
_TITULO = re.compile(r"^\s{0,3}(#{1,6})\s")
_NEGRITO_SOZINHO = re.compile(r"^\s{0,3}\*\*[^*]{1,200}\*\*:?$")
_SECAO_CONHECIDA = re.compile(r"^\s{0,3}(?:#{1,6}\s*|\*\*\s*)(feito|falta|decis(?:[õo]es|[ãa]o)|em aberto)\b", re.I)
# `_` separa palavra ("db_password", "api_key"); letra ou número colado não ("compass:", "passport", "monkey=").
_L = r"(?<![A-Za-z0-9])"
_R = r"(?![A-Za-z0-9])"
_SEGREDO = re.compile(
    _L + r"(?:senhas?|passw(?:or)?ds?|tokens?|secrets?|segredos?|chaves?|credenciais|credencial|credentials?"
    r"|api[ _-]?keys?|private[ _-]?keys?)" + _R +
    r"|secret|api[_-]?key"
    r"|" + _L + r"(?:pass|pwd|passwd)\s*[=:]\s*\S"
    r"|\bbearer\s+\S"
    r"|\bauthorization\W{0,3}basic\s+\S{6,}"
    r"|\b(?:sk|ghp|gho|ghs|xox[abprs]|AKIA|AIza)[-_A-Za-z0-9]{16,}"
    r"|\beyJ[A-Za-z0-9_-]{8,}"
    r"|\b[0-9a-fA-F]{32,}\b"
    r"|[A-Za-z0-9+_=-]{40,}"
    r"|\b\d{6,12}:[A-Za-z0-9_-]{30,}"   # token de bot do Telegram
    r"|(?<![A-Za-z0-9/+=])(?=[A-Za-z0-9/+=]*\d)(?=[A-Za-z0-9/+=]*[a-z])(?=[A-Za-z0-9/+=]*[A-Z])"
    r"(?=[A-Za-z0-9/+=]*[/+])[A-Za-z0-9/+=]{40}(?![A-Za-z0-9/+=])"   # chave secreta da AWS (tem "/")
    r"|[A-Za-z0-9_.-]{1,40}:[^\s:@/]{1,60}@[A-Za-z0-9.-]{1,60}", re.I)
SECOES_ORDEM = ("Feito", "Falta", "Decisões", "Em aberto")


def linha_com_segredo(linha):
    """True se a linha parece ter senha, token, chave ou sequencia longa de hex/base64."""
    return _SEGREDO.search(linha[:MAX_LINHA_REGEX]) is not None


def mostrar_caminho(p):
    """Caminho para texto injetado: sem '%' (R17) e sem quebra de linha."""
    return str(p).replace("%", "_").replace("\n", " ").replace("\r", " ")


_NOME_SECAO = {"feito": "Feito", "falta": "Falta", "decisões": "Decisões", "decisoes": "Decisões",
               "decisão": "Decisões", "decisao": "Decisões", "em aberto": "Em aberto"}


def secoes_do_estado(texto):
    """Quais das secoes Feito, Falta, Decisoes e Em aberto o ESTADO ja tem (na ordem canonica)."""
    achadas = set()
    for linha in (texto or "").splitlines():
        m = _SECAO_CONHECIDA.match(linha[:MAX_LINHA_REGEX])
        if m:
            achadas.add(_NOME_SECAO[m.group(1).lower()])
    return [n for n in SECOES_ORDEM if n in achadas]


def extrair_falta(texto, max_linhas=12, max_chars=2000, max_linha=220, filtro=None):
    """Linhas (sem as vazias) da secao 'Falta'; None se nao houver a secao. A secao acaba no proximo titulo
    do mesmo nivel ou acima. filtro(linha) -> linha, aplicado antes de cortar (ex.: tirar segredo)."""
    if not isinstance(texto, str):
        return None
    dentro, nivel, out, total = False, 0, [], 0
    for linha in texto.splitlines():
        linha = linha[:MAX_LINHA_REGEX]
        if not dentro:
            m = _FALTA_H.match(linha)
            if m:
                dentro, nivel = True, len(m.group(1))
            elif _FALTA_NEGRITO.match(linha):
                dentro, nivel = True, 0
            continue
        linha = linha.rstrip()
        t = _TITULO.match(linha)
        if (t and (nivel == 0 or len(t.group(1)) <= nivel)) or (nivel == 0 and _NEGRITO_SOZINHO.match(linha)):
            break
        if not linha.strip():
            continue
        if filtro:
            linha = filtro(linha)
        if len(linha) > max_linha:
            linha = linha[:max_linha - 1] + "…"
        if len(out) >= max_linhas or total + len(linha) + 1 > max_chars:
            break
        out.append(linha)
        total += len(linha) + 1
    return out if dentro else None


def sem_pct(texto):
    """Tira percentual do texto que vai ao modelo (R17: nenhum % nas saidas do kit)."""
    texto = re.sub(r"\s*%", " pct", texto)
    return re.sub(r"por\s+cento", "pct", texto, flags=re.I)


# ------------------------------------------------------------------------------------------- marcas, pastas e log
def pasta_privada(p):
    """Garante pasta propria (modo 700): cria se faltar e corrige o modo se ja existir e for nossa.
    Levanta OSError se o lugar for arquivo ou link."""
    p = Path(p)
    for _ in range(3):
        try:
            st = os.lstat(p)
        except FileNotFoundError:
            if not p.parent.exists():
                p.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.mkdir(p, 0o700)
                os.chmod(p, 0o700)
                return
            except FileExistsError:  # outra sessao criou ao mesmo tempo: confere de novo
                continue
        if not stat.S_ISDIR(st.st_mode):
            raise OSError(f"{p.name}: nao e pasta propria (arquivo ou link)")
        if stat.S_IMODE(st.st_mode) != 0o700 and st.st_uid == _euid():
            os.chmod(p, 0o700)
        return
    raise OSError(f"{p.name}: nao foi possivel criar")


def log_erro(hook, msg):
    """Registra 1 linha curta em KIT_DIR/erros.log (600); se nao der, 1 linha curta no stderr. Nunca levanta."""
    try:
        agora = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        linha = f"{agora} {hook}: {' '.join(str(msg).split())[:200]}"
        try:
            pasta_privada(kit_dir())
            caminho = kit_dir() / "erros.log"
            _sem_link(caminho)
            fd = os.open(caminho, os.O_WRONLY | os.O_APPEND | os.O_CREAT | _NOFOLLOW | _NONBLOCK, 0o600)
            try:
                if os.fstat(fd).st_size > LOG_MAX_BYTES:
                    raise OSError("log cheio")
                _fchmod600(fd)
                os.write(fd, (linha + "\n").encode("utf-8", errors="replace"))
            finally:
                os.close(fd)
        except Exception:
            sys.stderr.write("kit: " + linha[:250] + "\n")
    except Exception:
        pass


def _marca_caminho(nome, sid):
    return kit_dir() / "marcas" / f"{nome}-{sid}.json"


def marca_ler(nome, sid):
    try:
        _sem_link(_marca_caminho(nome, sid))
        fd = os.open(_marca_caminho(nome, sid), os.O_RDONLY | _NOFOLLOW | _NONBLOCK)
    except OSError:
        return {}
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return {}
        d = json.loads(os.read(fd, 10_000).decode("utf-8", errors="replace"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}
    finally:
        os.close(fd)


def marca_gravar(nome, sid, dado, hook=None):
    """Grava a marca por session_id (600; temporario exclusivo e troca atomica). False, com erro no log, se falhar."""
    tmp = None
    try:
        pasta_privada(kit_dir())
        pasta = kit_dir() / "marcas"
        pasta_privada(pasta)
        alvo = _marca_caminho(nome, sid)
        tmp = alvo.with_name(alvo.name + f".{os.getpid()}.{os.urandom(4).hex()}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(dado))
        os.replace(tmp, alvo)
        tmp = None
        limite = time.time() - IDADE_MARCA_S
        for e in os.scandir(pasta):  # marcas velhas saem sozinhas
            try:
                if e.is_file(follow_symlinks=False) and e.stat(follow_symlinks=False).st_mtime < limite:
                    os.unlink(e.path)
            except OSError:
                pass
        return True
    except Exception as e:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        log_erro(hook or nome, f"marca nao gravada ({type(e).__name__}: {e})")
        return False
