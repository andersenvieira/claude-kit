"""Apoio dos testes: pastas do repositório, HOME falso e execução de scripts. Só biblioteca padrão.
Nenhum teste toca o ~/.claude real: tudo roda num HOME temporário (HOME e USERPROFILE)."""
import atexit
import contextlib
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# O hook aviso-risco lê o registro e o estado ao ser carregado: sem isto, um teste que o carrega e roda um comando
# arriscado grava no ~/.claude/state real. Todo arquivo de teste importa este módulo (como `ajuda` ou `testes.ajuda`).
_ISOLADO = tempfile.mkdtemp(prefix="kit-teste-registro-")
os.environ.setdefault("AVISO_RISCO_LOG", os.path.join(_ISOLADO, "bloqueios.log"))
os.environ.setdefault("AVISO_RISCO_ESTADO", os.path.join(_ISOLADO, "estado-sudo.json"))
atexit.register(shutil.rmtree, _ISOLADO, True)

RAIZ = Path(__file__).resolve().parent.parent
HOOKS = RAIZ / "hooks"
KIT = RAIZ / "kit"

# Os testes nunca escrevem aqui; só usam como "ambiente que já tem coisa".
VARIAVEIS_LIMPAS = ("CLAUDE_CONFIG_DIR", "KIT_CONFIG", "KIT_VERSAO_URL", "KIT_VERSAO_CACHE_H", "KIT_AVISO_VERSAO",
                    "FREIO_PAUSA_MIN", "FREIO_CTX_MIN", "KIT_ROTA_LOG", "GUARDA_FLUXO", "AVISO_RISCO_ESTADO",
                    "KIT_CHROMIUM", "KIT_SEM_SANDBOX", "KIT_DIR", "KIT_ESTADO_DIR", "KIT_PAINEL_URL", "KIT_REVISOES",
                    "KIT_REGISTRO")


@contextlib.contextmanager
def casa_falsa():
    """HOME falso (pasta temporária) com ~/.claude vazio. Devolve (home, claude)."""
    with tempfile.TemporaryDirectory(prefix="kit-teste-") as d:
        home = Path(d)
        claude = home / ".claude"
        claude.mkdir()
        yield home, claude


def env_falso(home, **extra):
    env = {k: v for k, v in os.environ.items() if k not in VARIAVEIS_LIMPAS}
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.update({k: str(v) for k, v in extra.items()})
    return env


def rodar(script, *args, home, entrada="", timeout=20, cwd=None, **env):
    """Roda um script Python da biblioteca padrão com HOME falso; devolve CompletedProcess (texto)."""
    return subprocess.run([sys.executable, "-X", "utf8", str(script), *args], input=entrada, text=True,
                          capture_output=True, timeout=timeout, env=env_falso(home, **env), encoding="utf-8", cwd=cwd)


def hash_arvore(pasta):
    """Hash do conteúdo + nomes de uma árvore (arquivos e pastas vazias). Pasta inexistente = hash fixo."""
    h = hashlib.sha256()
    pasta = Path(pasta)
    if not pasta.exists():
        return "inexistente"
    for p in sorted(pasta.rglob("*")):
        rel = p.relative_to(pasta).as_posix()
        if p.is_symlink():
            h.update(("L:" + rel + "->" + os.readlink(p)).encode())
        elif p.is_dir():
            h.update(("D:" + rel).encode())
        else:
            h.update(("F:" + rel).encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def copiar_repo(destino):
    """Cópia do repositório sem .git nem __pycache__ (para testes que estragam um arquivo)."""
    shutil.copytree(RAIZ, destino, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"))
