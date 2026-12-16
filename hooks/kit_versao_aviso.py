#!/usr/bin/env python3
"""SessionStart (matcher startup): avisa em 1 linha quando existe versao nova do kit. Nao usa rede no hook.

1. Le so arquivos pequenos: ~/.claude/kit-versao, ~/.claude/kit/canal, ~/.claude/kit/origem e o cache
   ~/.claude/kit/versao-remota.json ({ts, canal, versao}). Nunca le o perfil nem a pasta rules/.
2. Cache com mais de 12 h (KIT_VERSAO_CACHE_H): dispara um processo filho em segundo plano com --buscar e
   segue sem esperar (stdin/stdout/stderr em DEVNULL, para o pipe do hook fechar na hora). O resultado
   aparece na PROXIMA sessao.
3. --buscar (prazo TOTAL de 3 s, mesmo se o servidor pingar 1 byte por segundo): raw.githubusercontent.com/
   <origem>/<canal>/VERSAO; se falhar, `gh api` (repo privado) com o que sobrou do prazo. Antes de abrir a rede,
   renova o `ts` do cache (guardando a versão boa anterior), para que as outras sessões não disparem outro filho.
   Sem rede ou erro: grava o cache com versao null (ou a boa anterior do mesmo canal) e fica calado.
4. Texto de fora e dado: so vale se for numero (4.1, 4.0.1, 4.0-beta.2). A linha impressa e montada aqui,
   com os numeros lidos, nunca com o texto que veio de fora.
5. Compara como numero (4.10 > 4.9; 4.0-beta.2 < 4.0). Sem versao nova: nenhuma saida (custo zero).
Desligar (sem aviso e sem consulta ao GitHub): variavel KIT_AVISO_VERSAO=0 (ou off/nao/false) ou arquivo vazio
~/.claude/local/sem-aviso. O hook sai calado antes de qualquer rede; --verificar (manual) continua funcionando.
--verificar: consulta agora, na tela, e mostra o motivo se falhar (usado por /kit-atualizar).
Funciona em Linux e Windows: so biblioteca padrao e processo em segundo plano com a opcao de cada sistema."""
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

RX_VERSAO = re.compile(r"([0-9]{1,4})\.([0-9]{1,4})(?:\.([0-9]{1,4}))?(?:-beta(?:\.([0-9]{1,4}))?)?")
RX_ORIGEM = re.compile(r"[A-Za-z0-9._-]{1,60}/[A-Za-z0-9._-]{1,100}")
RX_CANAL = re.compile(r"[A-Za-z0-9._/-]{1,60}")
BASE_PADRAO = "https://raw.githubusercontent.com"
RX_BASE = re.compile(r"https://[A-Za-z0-9.-]{1,100}(?::[0-9]{1,5})?|http://127\.0\.0\.1(?::[0-9]{1,5})?")
LIMITE_BYTES = 64
TIMEOUT_S = 3
HORAS_PADRAO = 12.0
DEVNULL = subprocess.DEVNULL
_FALHOU = object()


# ---------- versao como numero ----------

def parse(texto):
    """(maior, menor, patch|None, beta|None, n_beta|None) se o texto INTEIRO for uma versao valida; senao None."""
    if not isinstance(texto, str):
        return None
    m = RX_VERSAO.fullmatch(texto.strip())
    if not m:
        return None
    beta = "-beta" in m.group(0)
    return (int(m.group(1)), int(m.group(2)), None if m.group(3) is None else int(m.group(3)),
            beta, None if m.group(4) is None else int(m.group(4)))


def chave(v):
    """Chave de comparacao: final > beta; beta.10 > beta.2; 4.0 == 4.0.0."""
    return (v[0], v[1], v[2] or 0, 0 if v[3] else 1, v[4] or 0)


def formatar(v):
    """Texto remontado dos NUMEROS lidos (nunca do texto original)."""
    s = f"{v[0]}.{v[1]}" + ("" if v[2] is None else f".{v[2]}")
    if v[3]:
        s += "-beta" + ("" if v[4] is None else f".{v[4]}")
    return s


# ---------- arquivos locais ----------

def claude_dir():
    cfg = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    return Path(os.path.expanduser(cfg)) if cfg else Path(os.path.expanduser("~")) / ".claude"


def _ler(caminho, limite=4096):
    try:
        with open(caminho, "rb") as f:
            return f.read(limite).decode("utf-8", errors="replace")
    except OSError:
        return None


def ler_local(base):
    return parse(_ler(Path(base) / "kit-versao", 64))


def ler_canal(base):
    t = (_ler(Path(base) / "kit" / "canal", 128) or "").strip()
    if RX_CANAL.fullmatch(t) and ".." not in t and not t.startswith(("/", "-", ".")):
        return t
    return None


def ler_origem(base):
    t = (_ler(Path(base) / "kit" / "origem", 256) or "").strip()
    if RX_ORIGEM.fullmatch(t) and not any(p in (".", "..") for p in t.split("/")):
        return t
    return None


def ler_cache(base):
    try:
        d = json.loads(_ler(Path(base) / "kit" / "versao-remota.json", 4096) or "")
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def gravar_cache(base, canal, versao):
    pasta = Path(base) / "kit"
    pasta.mkdir(parents=True, exist_ok=True)
    alvo = pasta / "versao-remota.json"
    tmp = pasta / f"versao-remota.json.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"ts": time.time(), "canal": canal, "versao": versao}, f)
        os.replace(tmp, alvo)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def desligado(base):
    """Chave para nao consultar o GitHub: KIT_AVISO_VERSAO=0|off|nao|false ou o arquivo local/sem-aviso."""
    v = os.environ.get("KIT_AVISO_VERSAO", "").strip().lower()
    if v in ("0", "off", "nao", "não", "false", "no", "desligado"):
        return True
    try:
        return (Path(base) / "local" / "sem-aviso").is_file()
    except OSError:
        return False


def horas_cache():
    try:
        v = float(os.environ.get("KIT_VERSAO_CACHE_H", ""))
    except ValueError:
        return HORAS_PADRAO
    return v if math.isfinite(v) and v > 0 else HORAS_PADRAO


def precisa_buscar(cache, canal, agora, horas):
    if not isinstance(cache, dict) or cache.get("canal") != canal:
        return True
    ts = cache.get("ts")
    if isinstance(ts, bool) or not isinstance(ts, (int, float)) or not math.isfinite(ts):
        return True
    if ts > agora + 60:  # relogio andou para tras
        return True
    return agora - ts > horas * 3600


# ---------- aviso (so le o cache) ----------

def aviso(base):
    local, canal = ler_local(base), ler_canal(base)
    if local is None or canal is None:
        return None
    cache = ler_cache(base)
    if not cache or cache.get("canal") != canal:
        return None
    remota = parse(cache.get("versao"))
    if remota is not None and chave(remota) > chave(local):
        return f"Kit {formatar(remota)} disponível (você tem {formatar(local)}): rode /kit-atualizar"
    return None


# ---------- segundo plano ----------

def opcoes_segundo_plano(sistema=None):
    """Opcoes do Popen para o filho nao segurar o hook: Linux = sessao nova; Windows = destacado + grupo novo."""
    sistema = sistema or os.name
    kw = {"stdin": DEVNULL, "stdout": DEVNULL, "stderr": DEVNULL, "close_fds": True}
    if sistema == "nt":
        kw["creationflags"] = (getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
                               | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200))
    else:
        kw["start_new_session"] = True
    return kw


def disparar_busca(sistema=None, popen=subprocess.Popen):
    """Inicia `kit_versao_aviso.py --buscar` sem esperar. Nunca levanta."""
    try:
        popen([sys.executable, "-X", "utf8", os.path.abspath(__file__), "--buscar"], **opcoes_segundo_plano(sistema))
    except Exception:
        pass


# ---------- busca (so aqui usa rede) ----------

def url_base(valor):
    """Base da URL: https qualquer ou http so em 127.0.0.1 (testes). Outra coisa: None."""
    if valor is None:
        return BASE_PADRAO
    v = str(valor).strip().rstrip("/")
    return v if RX_BASE.fullmatch(v) else None


def _versao_de_bytes(dado):
    if not isinstance(dado, (bytes, bytearray)) or len(dado) > LIMITE_BYTES:
        return None
    try:
        v = parse(bytes(dado).decode("ascii"))
    except UnicodeDecodeError:
        return None
    return formatar(v) if v else None


def _http_versao(url):
    """Versao 'x.y' | None | _FALHOU, com prazo TOTAL de TIMEOUT_S (o timeout do urllib vale por leitura)."""
    saida = {}

    def trabalho():
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "claude-kit-versao"})
            with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
                saida["v"] = _versao_de_bytes(r.read(LIMITE_BYTES + 1))
        except Exception:
            saida["falhou"] = True

    th = threading.Thread(target=trabalho, daemon=True)
    th.start()
    th.join(TIMEOUT_S)
    if th.is_alive() or "v" not in saida:
        return _FALHOU
    return saida["v"]


def consultar(base):
    """(versao 'x.y' | None, motivo | None). So devolve o que passar no regex de numero."""
    inicio = time.monotonic()
    origem, canal = ler_origem(base), ler_canal(base)
    if not origem or not canal:
        return None, "o kit não tem origem ou canal válidos em ~/.claude/kit"
    raiz = url_base(os.environ.get("KIT_VERSAO_URL"))
    if raiz is None:
        return None, "KIT_VERSAO_URL inválida"
    motivo = "sem rede ou o servidor não respondeu"
    v = _http_versao(f"{raiz}/{origem}/{urllib.parse.quote(canal, safe='/')}/VERSAO")
    if v is not _FALHOU:
        if v:
            return v, None
        motivo = "a resposta não é um número de versão"
    sobra = TIMEOUT_S - (time.monotonic() - inicio)
    if os.environ.get("KIT_VERSAO_URL") is None and sobra <= 0:
        return None, motivo + "; o prazo de 3 s acabou antes do gh"
    if os.environ.get("KIT_VERSAO_URL") is None:  # só no endereço oficial; endereço de teste não chama o gh
        gh = shutil.which("gh")
        if gh:
            try:
                p = subprocess.run([gh, "api", f"repos/{origem}/contents/VERSAO?ref={urllib.parse.quote(canal, safe='')}",
                                    "-H", "Accept: application/vnd.github.raw"],
                                   capture_output=True, timeout=sobra, stdin=DEVNULL)
                if p.returncode == 0:
                    v = _versao_de_bytes(p.stdout)
                    if v:
                        return v, None
                    motivo = "a resposta não é um número de versão"
                else:
                    motivo += "; o gh também falhou (está logado?)"
            except Exception:
                motivo += "; o gh também falhou"
        else:
            motivo += "; o gh não está instalado (precisa dele se o repositório for privado)"
    return None, motivo


def buscar(base):
    """Consulta e grava o cache (sempre, para nao tentar de novo antes do prazo). Devolve 'x.y' ou None."""
    base = Path(base)
    v, _ = consultar_e_gravar(base)
    return v


def _guardar_versao_boa(base, canal):
    """Versao 'x.y' ja gravada para ESTE canal (a ultima boa), ou None."""
    antigo = ler_cache(base) or {}
    ant = parse(antigo.get("versao")) if antigo.get("canal") == canal else None
    return formatar(ant) if ant else None


def consultar_e_gravar(base):
    canal = ler_canal(base)
    if canal:  # marca o prazo ANTES da rede: se o filho demorar ou morrer, a proxima sessao nao dispara outro
        try:
            gravar_cache(base, canal, _guardar_versao_boa(base, canal))
        except Exception:
            pass
    v, motivo = consultar(base)
    if canal:
        if v is None:
            v_gravar = _guardar_versao_boa(base, canal)
        else:
            v_gravar = v
        try:
            gravar_cache(base, canal, v_gravar)
        except Exception:
            pass
    return v, motivo


def verificar(base):
    local, canal = ler_local(base), ler_canal(base)
    if local is None:
        return "O kit não está instalado aqui (falta ~/.claude/kit-versao). Rode o instalador."
    v, motivo = consultar_e_gravar(Path(base))
    if v is None:
        return f"Não consegui consultar a versão nova: {motivo}."
    remota = parse(v)
    if chave(remota) > chave(local):
        return f"Kit {formatar(remota)} disponível (você tem {formatar(local)}): rode /kit-atualizar"
    return f"Kit em dia: você tem {formatar(local)} e o canal {canal} está em {formatar(remota)}."


def _utf8():
    for f in (sys.stdin, sys.stdout):
        try:
            f.reconfigure(encoding="utf-8")
        except Exception:
            pass


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    _utf8()
    base = claude_dir()
    try:
        if "--buscar" in argv:
            if not desligado(base):
                buscar(base)
            return 0
        if "--verificar" in argv:
            print(verificar(base))
            return 0
        try:
            if not sys.stdin.isatty():
                sys.stdin.read(1_000_000)
        except Exception:
            pass
        if desligado(base) or ler_local(base) is None or ler_canal(base) is None or ler_origem(base) is None:
            return 0
        if precisa_buscar(ler_cache(base), ler_canal(base), time.time(), horas_cache()):
            disparar_busca()
        linha = aviso(base)
        if linha:
            print(linha)
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
