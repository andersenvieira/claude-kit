#!/usr/bin/env python3
"""Preparador guiado de máquina limpa (Linux e Windows) para o claude-kit v4.

Simula por padrão (nada muda sem --aplicar). Apenas biblioteca padrão.
Fluxo modular (opt-in):
  prerequisitos, claude, agy, kit, gemini, remoto, tailscale, backup, contas

Segurança:
- URLs externas e comandos com sudo exigem confirmação explícita (ou flags
  dedicadas --aceitar-externos / --aceitar-sudo em modo --nao-interativo).
- A instalação do Kit v4 em ~/.claude delega 100% ao instalar.py do repositório.
- O módulo remoto nunca usa NOPASSWD: ALL; gera wrapper fixo em /usr/local/sbin
  e regra mínima em /etc/sudoers.d/<usuario> validada com visudo -cf antes e depois.
"""
import argparse
import base64
import binascii
import getpass
import importlib.util
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent


def _carregar_perfil():
    caminho = REPO / "kit" / "perfil.py"
    spec = importlib.util.spec_from_file_location("_kit_perfil", str(caminho))
    if spec is None or spec.loader is None:
        raise ImportError(f"não foi possível carregar {caminho}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_perfil = _carregar_perfil()

MODULOS_ORDEM = (
    "prerequisitos",
    "claude",
    "agy",
    "kit",
    "gemini",
    "remoto",
    "tailscale",
    "backup",
    "contas",
)
MODULOS_PADRAO_NAO_INTERATIVO = ("prerequisitos", "kit", "gemini", "contas")

URLS_OFICIAIS = {
    "claude_posix": "https://claude.ai/install.sh",
    "claude_windows": "https://claude.ai/install.ps1",
    "agy_posix": "https://antigravity.google/cli/install.sh",
    "agy_windows": "https://antigravity.google/cli/install.ps1",
    "tailscale_posix": "https://tailscale.com/install.sh",
}

USUARIOS_BLOQUEADOS = frozenset({
    "root", "admin", "administrator", "sudo", "wheel", "daemon",
    "bin", "sys", "sync", "nobody", "sshd", "operator", "adm",
    "www-data", "systemd-network", "systemd-resolve", "messagebus",
})
GRUPOS_PRIVILEGIADOS = frozenset({
    "root", "sudo", "wheel", "admin", "administrator", "adm",
    "docker", "lxd", "staff", "shadow", "disk", "operator",
})
TIPOS_CHAVE_SSH = frozenset({"ssh-ed25519", "ssh-rsa", "ecdsa-sha2-nistp256"})

RX_USUARIO = re.compile(r"^[a-z_][a-z0-9_-]{1,31}$")
RX_COMENTARIO_SSH = re.compile(r"^[A-Za-z0-9_.:@+-]{1,64}$")
RX_CAMINHO_ABSOLUTO = re.compile(r"^/[A-Za-z0-9_./-]+$")
RX_SEGREDO_EXTRA = re.compile(
    r"(?:ghp_|github_pat_|sk-ant-|AKIA)[A-Za-z0-9_]{8,}|Bearer\s+[A-Za-z0-9._-]+",
    re.I,
)

NOME_REGRA_GEMINI = "kit-v4-espelho.md"
LIMITE_CHAVE_BYTES = 4096
LIMITE_DOWNLOAD_BYTES = 2 * 1024 * 1024  # 2 MiB para instaladores oficiais
LARGURA_CAIXA = 76
LINHA_PATH_LOCAL_BIN = 'export PATH="$HOME/.local/bin:$PATH"'


class ErroPreparo(Exception):
    """Erro de validação, confirmação ou execução do preparador."""


def dizer(texto=""):
    """Imprime linha de forma segura no stdout atual."""
    print(texto)


def cabecalho_secao(titulo, passo=None, total=None):
    """Imprime cabeçalho espaçado com moldura simples (até 76 colunas para SSH 80x24)."""
    rotulo = f"[{passo}/{total}] {titulo}" if (passo is not None and total is not None) else str(titulo)
    miolo = f" {rotulo} "[: LARGURA_CAIXA - 2]
    larg = max(4, min(LARGURA_CAIXA - 2, len(miolo) + 2))
    borda = "─" * larg
    dizer("")
    dizer(f"┌{borda}┐")
    dizer(f"│{miolo.ljust(larg)}│")
    dizer(f"└{borda}┘")


def linha_status(rotulo, estado, detalhe=""):
    """Imprime linha alinhada de status com tag clara ([OK], [FALTA], [FALHOU], ...)."""
    tag = f"[{estado}]"
    sufixo = f" {detalhe}" if detalhe else ""
    dizer(f"  {rotulo:<18} {tag:<12}{sufixo}")


def _limpar_saida_instalador(texto, nome=""):
    """Filtra linhas puras de trace ('+ ...') mantendo mensagens úteis e erros."""
    linhas = [l.rstrip() for l in str(texto or "").splitlines() if l.strip()]
    filtradas = [l for l in linhas if not re.match(r"^\++\s", l)]
    if not filtradas and linhas:
        return linhas[-15:]
    return filtradas


def sistema_atual():
    """Retorna 'Windows', 'Linux' ou 'Darwin' sem consultar WMI.

    Em ambientes de teste sem os.geteuid (como SIMULA_WINDOWS), trata como Windows.
    """
    if os.name == "nt" or not hasattr(os, "geteuid"):
        return "Windows"
    return _perfil.sistema_atual()


def _home_usuario_atual():
    """HOME efetivo considerando HOME no ambiente (inclusive HOME falso em testes)."""
    env_home = os.environ.get("HOME") or os.environ.get("USERPROFILE")
    if env_home:
        return Path(env_home)
    return Path.home()


def _destino_claude_padrao():
    env_dir = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    return _home_usuario_atual() / ".claude"


def _destino_gemini_padrao():
    return _home_usuario_atual() / ".gemini"


def _changelog_infra_padrao():
    return _home_usuario_atual() / "docs" / "CHANGELOG_INFRA.md"


def _validar_destino(caminho, nome="destino"):
    """Valida caminho de destino recusando caractere de controle, ':' fora de drive Windows e espaço/ponto final."""
    p = Path(caminho)
    s = str(p)
    if not s or any(ord(c) < 32 for c in s):
        raise ErroPreparo(f"{nome} inválido: contém caractere de controle ou está vazio")
    if s.endswith((" ", ".")) or (":" in s[2:] if len(s) > 1 and s[1] == ":" else ":" in s):
        raise ErroPreparo(f"{nome} inválido para escrita segura: {s}")
    return p


def _recusar_symlink_em_arvore(raiz, alvo):
    """Recusa link simbólico em raiz, em cada pasta intermediária até alvo e no próprio alvo."""
    raiz = Path(raiz)
    alvo = Path(alvo)
    try:
        rel = alvo.relative_to(raiz)
    except ValueError:
        if alvo.is_symlink() or alvo.parent.is_symlink():
            raise ErroPreparo(f"recusado: caminho envolve link simbólico ({alvo})")
        return
    atual = raiz
    if atual.is_symlink():
        raise ErroPreparo(f"recusado: pasta base é link simbólico ({atual})")
    for parte in rel.parts:
        atual = atual / parte
        if atual.is_symlink():
            raise ErroPreparo(f"recusado: caminho envolve link simbólico ({atual})")


def _chmod_seguro(caminho, modo):
    """Aplica chmod apenas onde suportado (sem falhar no Windows)."""
    if sistema_atual() == "Windows":
        return
    try:
        os.chmod(caminho, modo)
    except OSError:
        pass


def _ler_texto_seguro(caminho, limite=512 * 1024, obrigatorio=True):
    """Lê arquivo regular sem seguir symlink com limite de tamanho."""
    p = Path(caminho)
    if p.is_symlink() or p.parent.is_symlink():
        raise ErroPreparo(f"recusado: leitura envolve link simbólico ({p})")
    if not p.exists():
        if obrigatorio:
            raise ErroPreparo(f"arquivo não encontrado: {p}")
        return None
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(p), flags)
    except OSError as exc:
        raise ErroPreparo(f"não foi possível abrir arquivo ({p}): {exc}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ErroPreparo(f"recusado: não é arquivo regular ({p})")
        if st.st_size > limite:
            raise ErroPreparo(f"recusado: arquivo excede {limite} bytes ({p})")
        dados = os.read(fd, limite + 1)
    finally:
        os.close(fd)
    if len(dados) > limite:
        raise ErroPreparo(f"recusado: conteúdo excede {limite} bytes ({p})")
    try:
        return dados.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise ErroPreparo(f"recusado: arquivo não está em UTF-8 válido ({p})") from exc


def _escrever_atomico(caminho, conteudo, modo=0o600, raiz=None):
    """Escrita atômica UTF-8 em arquivo regular, recusando symlink no destino."""
    caminho = Path(caminho)
    if raiz is not None:
        _recusar_symlink_em_arvore(raiz, caminho)
    if caminho.is_symlink():
        raise ErroPreparo(f"recusado: destino é link simbólico ({caminho})")
    caminho.parent.mkdir(parents=True, exist_ok=True)
    if caminho.parent.is_symlink():
        raise ErroPreparo(f"recusado: pasta destino é link simbólico ({caminho.parent})")
    if raiz is not None:
        _recusar_symlink_em_arvore(raiz, caminho)
    fd, tmp = tempfile.mkstemp(prefix="." + caminho.name + ".", suffix=".tmp", dir=str(caminho.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(conteudo)
        _chmod_seguro(tmp, modo)
        if caminho.is_symlink():
            raise ErroPreparo(f"recusado: destino virou link simbólico ({caminho})")
        os.replace(tmp, caminho)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _executar_cmd(cmd, entrada=None, timeout=120, executor=None):
    """Executa comando sem shell intermediário e decodifica saída com segurança."""
    if executor is not None:
        return executor(cmd, entrada=entrada, timeout=timeout)
    return subprocess.run(
        cmd,
        input=entrada,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        shell=False,
    )


def _resolver_binario_local(nome, sistema=None, home=None):
    """Resolve binário no PATH ou em ~/.local/bin (retorna (caminho, fora_do_path))."""
    sistema = sistema or sistema_atual()
    bin_path = _perfil.resolver_programa(nome, sistema=sistema)
    if bin_path:
        return bin_path, False
    if nome not in ("claude", "agy", "kit-preparar"):
        return None, False
    home_dir = Path(home) if home is not None else _home_usuario_atual()
    local_dir = home_dir / ".local"
    local_bin = local_dir / "bin"
    try:
        if home_dir.is_symlink() or local_dir.is_symlink() or local_bin.is_symlink():
            return None, False
        exts = (".exe", ".cmd") if (sistema == "Windows" and nome == "kit-preparar") else (
            (".exe",) if sistema == "Windows" else ("",)
        )
        for ext in exts:
            cand = local_bin / f"{nome}{ext}"
            if not cand.is_symlink() and cand.is_file():
                if sistema == "Windows" or os.access(str(cand), os.X_OK):
                    return str(cand), True
    except OSError:
        return None, False
    return None, False


def verificar_binario_saude(nome, caminho_bin, executor=None):
    """Executa '<bin> --version' e diagnostica falhas conhecidas como pclmul/SIGILL no agy."""
    if not caminho_bin:
        return {"ok": False, "versao": None, "diagnostico": "binário não encontrado"}
    cmd_ver = [caminho_bin, "--config", os.devnull, "--version"] if nome == "rclone" else [caminho_bin, "--version"]
    try:
        r = _executar_cmd(cmd_ver, timeout=5, executor=executor)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "versao": None, "diagnostico": f"falhou ao executar --version ({exc})"}
    bruto = "\n".join(p for p in (getattr(r, "stdout", ""), getattr(r, "stderr", "")) if p)
    if r.returncode == 0:
        linhas = [l.strip() for l in bruto.splitlines() if l.strip()]
        versao = linhas[0][:80] if linhas else "instalado"
        return {"ok": True, "versao": versao, "diagnostico": ""}
    baixo = bruto.lower()
    if nome == "agy" and (
        r.returncode in (-4, 132)
        or "pclmul" in baixo
        or "sigill" in baixo
        or "illegal instruction" in baixo
        or "instrução ilegal" in baixo
    ):
        return {
            "ok": False,
            "versao": None,
            "diagnostico": (
                "CPU sem instrução pclmul (SIGILL). Em VM (ex.: Proxmox VE/KVM), troque o tipo de CPU "
                "para 'host' ou 'x86-64-v3', reinicie a VM e use [3] Reinstalar agy."
            ),
        }
    return {
        "ok": False,
        "versao": None,
        "diagnostico": f"falhou ao executar --version (código {r.returncode}) — recomenda-se reinstalar",
    }


def _versao_binario(caminho_bin):
    """Lê primeira linha da versão de um binário em modo somente leitura."""
    saude = verificar_binario_saude("", caminho_bin)
    return saude["versao"] if saude["ok"] else ("instalado" if caminho_bin else None)


def _path_local_bin_ativo(home=None):
    """Retorna True se ~/.local/bin constar no PATH do processo atual."""
    home_dir = Path(home) if home is not None else _home_usuario_atual()
    alvo = os.path.normcase(os.path.abspath(str(home_dir / ".local" / "bin")))
    for pasta in str(os.environ.get("PATH") or "").split(os.pathsep):
        limpa = pasta.strip().strip('"')
        if not limpa:
            continue
        try:
            if os.path.normcase(os.path.abspath(limpa)) == alvo:
                return True
        except OSError:
            continue
    return False


def detectar_ambiente(destino_claude, destino_gemini, sistema=None, executor=None, home=None):
    """Inspeciona SO, executáveis instalados, saúde e estado local do Kit v4 sem alterar nada."""
    sistema = sistema or sistema_atual()
    ferramentas = {}
    com_saude = {"git", "claude", "agy", "tailscale", "rclone", "rsync"}
    for nome in ("git", "python3", "py", "curl", "gh", "rclone", "rsync", "zstd", "tailscale", "claude", "agy"):
        bin_path, fora_path = _resolver_binario_local(nome, sistema=sistema, home=home)
        if not bin_path:
            ferramentas[nome] = {
                "caminho": None,
                "presente": False,
                "fora_do_path": False,
                "saudavel": False,
                "versao": None,
                "diagnostico": "",
                "estado": "FALTA",
            }
            continue
        if nome in com_saude:
            saude = verificar_binario_saude(nome, bin_path, executor=executor)
        else:
            saude = {"ok": True, "versao": None, "diagnostico": ""}
        if not saude["ok"]:
            estado = "FALHOU"
        elif fora_path:
            estado = "FORA_PATH"
        else:
            estado = "OK"
        ferramentas[nome] = {
            "caminho": bin_path,
            "presente": True,
            "fora_do_path": fora_path,
            "saudavel": saude["ok"],
            "versao": saude["versao"],
            "diagnostico": saude["diagnostico"],
            "estado": estado,
        }

    versao_kit = None
    arq_versao = Path(destino_claude) / "kit-versao"
    try:
        if arq_versao.is_file() and not arq_versao.is_symlink():
            versao_kit = arq_versao.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        versao_kit = None

    espelho_path = Path(destino_gemini) / "config" / "rules" / NOME_REGRA_GEMINI
    atalho_bin, _ = _resolver_binario_local("kit-preparar", sistema=sistema, home=home)
    return {
        "sistema": sistema,
        "ferramentas": ferramentas,
        "kit_versao_instalada": versao_kit,
        "espelho_gemini_presente": espelho_path.is_file(),
        "espelho_gemini_caminho": str(espelho_path),
        "path_local_bin_ok": _path_local_bin_ativo(home=home),
        "atalho_curto_presente": bool(atalho_bin),
    }


def detectar_status_logins(diagnostico, destino_claude, sistema=None, executor=None):
    """Checa status somente leitura de Claude, agy, Tailscale, GitHub e rclone sem expor segredos."""
    sistema = sistema or diagnostico.get("sistema") or sistema_atual()
    ferr = diagnostico.get("ferramentas", {})
    status = {}

    cl_info = ferr.get("claude", {})
    if not cl_info.get("presente"):
        status["claude"] = "AUSENTE"
    elif not cl_info.get("saudavel"):
        status["claude"] = "FALHOU"
    else:
        cred = Path(destino_claude) / ".credentials.json"
        autenticado = (cred.is_file() and not cred.is_symlink()) or bool(os.environ.get("ANTHROPIC_API_KEY"))
        status["claude"] = "OK" if autenticado else "PENDENTE"

    agy_info = ferr.get("agy", {})
    if not agy_info.get("presente"):
        status["agy"] = "AUSENTE"
    elif not agy_info.get("saudavel"):
        status["agy"] = "FALHOU"
    else:
        try:
            r = _executar_cmd([agy_info["caminho"], "login", "--status"], timeout=6, executor=executor)
            status["agy"] = "OK" if r.returncode == 0 else "PENDENTE"
        except (OSError, subprocess.TimeoutExpired):
            status["agy"] = "PENDENTE"

    ts_info = ferr.get("tailscale", {})
    if not ts_info.get("presente"):
        status["tailscale"] = "AUSENTE"
    elif not ts_info.get("saudavel"):
        status["tailscale"] = "FALHOU"
    else:
        try:
            r = _executar_cmd([ts_info["caminho"], "status"], timeout=6, executor=executor)
            status["tailscale"] = "OK" if r.returncode == 0 else "PENDENTE"
        except (OSError, subprocess.TimeoutExpired):
            status["tailscale"] = "PENDENTE"

    gh_info = ferr.get("gh", {})
    if not gh_info.get("presente"):
        status["gh"] = "AUSENTE"
    else:
        try:
            r = _executar_cmd([gh_info["caminho"], "auth", "status"], timeout=6, executor=executor)
            status["gh"] = "OK" if r.returncode == 0 else "PENDENTE"
        except (OSError, subprocess.TimeoutExpired):
            status["gh"] = "PENDENTE"

    rc_info = ferr.get("rclone", {})
    if not rc_info.get("presente"):
        status["rclone"] = "AUSENTE"
    else:
        cfg = _encontrar_rclone_conf(sistema) if executor is None else Path("rclone.conf")
        if cfg is None:
            status["rclone"] = "PENDENTE"
        else:
            cmd_rc = [rc_info["caminho"], "--config", str(cfg), "listremotes"] if executor is None else [
                rc_info["caminho"], "listremotes"
            ]
            try:
                r = _executar_cmd(cmd_rc, timeout=6, executor=executor)
                if r.returncode != 0:
                    status["rclone"] = "PENDENTE"
                else:
                    limpas = [
                        l.strip() for l in sanitizar_saida(r.stdout).splitlines()
                        if l.strip() and l.strip() != "[omitido]"
                    ]
                    status["rclone"] = f"OK ({len(limpas)} remote(s))" if limpas else "PENDENTE"
            except (OSError, subprocess.TimeoutExpired):
                status["rclone"] = "PENDENTE"

    return status


def _linha_tem_local_bin(conteudo):
    for linha in str(conteudo or "").splitlines():
        limpa = linha.strip()
        if not limpa or limpa.startswith("#"):
            continue
        if ".local/bin" in limpa and "PATH" in limpa:
            return True
    return False


def garantir_path_local_bin(aplicar=False, sistema=None, home=None):
    """Confere ou adiciona export PATH=\"$HOME/.local/bin:$PATH\" em ~/.bashrc (e ~/.profile) com backup."""
    sistema = sistema or sistema_atual()
    home_dir = Path(home) if home is not None else _home_usuario_atual()
    if sistema == "Windows":
        dizer("[path] Windows: confira se %USERPROFILE%\\.local\\bin está no PATH do usuário.")
        return {"aplicado": False, "arquivos": [], "backups": []}

    alvos = [home_dir / ".bashrc"]
    prof = home_dir / ".profile"
    if prof.exists() or prof.is_symlink():
        alvos.append(prof)

    alterar = []
    for arq in alvos:
        _recusar_symlink_em_arvore(home_dir, arq)
        conteudo = _ler_texto_seguro(arq, limite=512 * 1024, obrigatorio=False)
        if not _linha_tem_local_bin(conteudo):
            alterar.append((arq, conteudo))

    if not alterar:
        dizer("[path] ~/.local/bin já está configurado no shell.")
        if aplicar:
            _injetar_local_bin_no_ambiente(home_dir)
        return {"aplicado": False, "arquivos": [], "backups": []}

    caminhos = [str(a) for a, _ in alterar]
    if not aplicar:
        dizer(f"[path] Simulação: acrescentaria {LINHA_PATH_LOCAL_BIN} em: {', '.join(caminhos)}")
        return {"aplicado": False, "arquivos": caminhos, "backups": []}

    backups = []
    carimbo = datetime.now().strftime("%Y%m%d-%H%M%S")
    bloco = f"# claude-kit: ~/.local/bin no PATH\n{LINHA_PATH_LOCAL_BIN}\n"
    for arq, anterior in alterar:
        _recusar_symlink_em_arvore(home_dir, arq)
        modo_arq = 0o644
        if anterior is not None:
            try:
                modo_arq = stat.S_IMODE(os.lstat(arq).st_mode)
            except OSError:
                modo_arq = 0o600
            bak = arq.with_name(f"{arq.name}.bak-{carimbo}")
            _recusar_symlink_em_arvore(home_dir, bak)
            _escrever_atomico(bak, anterior, modo=(modo_arq & 0o600), raiz=home_dir)
            backups.append(str(bak))
        novo = ((anterior.rstrip("\n") + "\n\n") if (anterior and anterior.strip()) else "") + bloco
        _escrever_atomico(arq, novo, modo=modo_arq, raiz=home_dir)

    _injetar_local_bin_no_ambiente(home_dir)
    dizer(f"[path] PATH atualizado em: {', '.join(caminhos)}" + (f" (backups: {', '.join(backups)})" if backups else ""))
    return {"aplicado": True, "arquivos": caminhos, "backups": backups}


def _injetar_local_bin_no_ambiente(home_dir):
    local_bin = str(Path(home_dir) / ".local" / "bin")
    atual = os.environ.get("PATH", "")
    partes = [p for p in atual.split(os.pathsep) if p]
    if not _path_local_bin_ativo(home=home_dir):
        os.environ["PATH"] = os.pathsep.join([local_bin] + partes) if partes else local_bin


def instalar_atalho_curto(aplicar=False, sistema=None, home=None, repo=None):
    """Cria atalho curto 'kit-preparar' em ~/.local/bin sem seguir links simbólicos."""
    sistema = sistema or sistema_atual()
    home_dir = Path(home) if home is not None else _home_usuario_atual()
    repo_dir = Path(repo) if repo is not None else REPO
    prep_py = repo_dir / "preparar.py"
    if prep_py.is_symlink() or not prep_py.is_file():
        raise ErroPreparo(f"preparar.py inválido ou ausente em {repo_dir}")
    _validar_destino(prep_py, "caminho de preparar.py")

    if sistema == "Windows":
        alvo = home_dir / ".local" / "bin" / "kit-preparar.cmd"
        prep_txt = str(prep_py)
        if any(c in prep_txt for c in ('"', "\r", "\n", "%", "!", "&", "|", "<", ">", "^")):
            raise ErroPreparo("caminho de preparar.py contém caracteres não suportados para atalho .cmd")
        conteudo = f'@echo off\r\npy -X utf8 "{prep_txt}" %*\r\n'
    else:
        alvo = home_dir / ".local" / "bin" / "kit-preparar"
        conteudo = f"#!/bin/sh\nexec python3 -X utf8 {shlex.quote(str(prep_py))} \"$@\"\n"

    _recusar_symlink_em_arvore(home_dir, alvo)
    if not aplicar:
        dizer(f"[atalho] Simulação: criaria comando curto em {alvo}")
        return {"aplicado": False, "caminho": str(alvo)}

    _escrever_atomico(alvo, conteudo, modo=0o755, raiz=home_dir)
    dizer(f"[atalho] Comando curto criado: {alvo} (use: kit-preparar)")
    return {"aplicado": True, "caminho": str(alvo)}


def _confirmar(pergunta, padrao=False, nao_interativo=False, autorizado=False, entrada_fn=None):
    """Exige confirmação explícita. Em modo não-interativo exige flag de autorização."""
    if nao_interativo:
        return bool(autorizado)
    sufixo = "S/n" if padrao else "s/N"
    prompt = f"{pergunta} [{sufixo}]: "
    try:
        bruto = entrada_fn(prompt) if entrada_fn is not None else input(prompt)
        resp = str(bruto or "").strip().lower()
    except EOFError:
        return False
    if not resp:
        return padrao
    return resp in ("s", "sim", "y", "yes")


# ---------- Validação e geração remota (Linux sem root / Windows orientado) ----------

def validar_usuario(nome, papel="usuário remoto"):
    """Valida nome POSIX não-privilegiado para usuário remoto ou dono."""
    if not isinstance(nome, str) or not RX_USUARIO.fullmatch(nome):
        raise ErroPreparo(
            f"{papel} inválido ({nome!r}): use 2 a 32 caracteres [a-z0-9_-], começando por letra minúscula ou '_'"
        )
    if nome in USUARIOS_BLOQUEADOS:
        raise ErroPreparo(f"{papel} recusado: '{nome}' é conta privilegiada ou de sistema")
    return nome


def validar_chave_ssh(texto):
    """Valida chave pública OpenSSH de linha única sem opções embutidas nem caracteres de controle."""
    if not isinstance(texto, str):
        raise ErroPreparo("chave SSH inválida: esperado texto")
    if len(texto.encode("utf-8", errors="replace")) > LIMITE_CHAVE_BYTES:
        raise ErroPreparo(f"chave SSH inválida: tamanho excede {LIMITE_CHAVE_BYTES} bytes")
    if any(ch in texto for ch in ("\r", "\n", "\x00")) or any(ord(c) < 32 or ord(c) == 127 for c in texto):
        raise ErroPreparo("chave SSH inválida: deve ter uma única linha sem caracteres de controle")
    limpa = texto.strip()
    if not limpa:
        raise ErroPreparo("chave SSH vazia")
    partes = limpa.split()
    if len(partes) not in (2, 3):
        raise ErroPreparo("chave SSH inválida: formato esperado '<tipo> <base64> [comentário]'")
    tipo, corpo = partes[0], partes[1]
    if tipo not in TIPOS_CHAVE_SSH:
        raise ErroPreparo(
            f"chave SSH inválida: tipo '{tipo}' não permitido (permitidos: {', '.join(sorted(TIPOS_CHAVE_SSH))})"
        )
    try:
        bruto = base64.b64decode(corpo.encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError, ValueError) as exc:
        raise ErroPreparo(f"chave SSH inválida: base64 malformado ({exc})") from exc
    if len(bruto) < 32:
        raise ErroPreparo("chave SSH inválida: material criptográfico curto demais")
    if len(partes) == 3 and not RX_COMENTARIO_SSH.fullmatch(partes[2]):
        raise ErroPreparo("chave SSH inválida: comentário contém caracteres não permitidos")
    return " ".join(partes)


def ler_chave_ssh_arquivo(caminho):
    """Lê chave pública SSH de arquivo regular local (não-symlink, até 4 KB) e valida o conteúdo."""
    conteudo = _ler_texto_seguro(caminho, limite=LIMITE_CHAVE_BYTES, obrigatorio=True).rstrip("\r\n")
    return validar_chave_ssh(conteudo)


def _validar_caminho_absoluto(caminho, nome="caminho do binário"):
    """Valida caminho absoluto POSIX sem '..' nem caracteres especiais."""
    if not isinstance(caminho, str) or not RX_CAMINHO_ABSOLUTO.fullmatch(caminho) or caminho.endswith("/"):
        raise ErroPreparo(f"{nome} inválido (exige caminho absoluto seguro): {caminho!r}")
    if ".." in caminho.split("/"):
        raise ErroPreparo(f"{nome} inválido ('..' proibido): {caminho!r}")
    return caminho


def _resolver_caminho_agy_linux(dono, caminho_agy=None, exigir_real=False):
    """Resolve caminho absoluto seguro do binário agy sem depender de $PATH/${HOME} no wrapper."""
    if caminho_agy:
        limpo = _validar_caminho_absoluto(caminho_agy, "caminho do binário agy")
        if exigir_real:
            p = Path(limpo)
            if p.is_symlink() or not p.is_file() or not os.access(str(p), os.X_OK):
                raise ErroPreparo(f"binário agy inválido ou não executável: {limpo}")
        return limpo

    candidatos = []
    detectado = _perfil.resolver_programa("agy", sistema="Linux")
    if detectado:
        candidatos.append(detectado)
    candidatos.extend([
        str(Path("/home") / dono / ".local" / "bin" / "agy"),
        "/usr/local/bin/agy",
        "/usr/bin/agy",
    ])
    for cand in candidatos:
        if not RX_CAMINHO_ABSOLUTO.fullmatch(cand) or ".." in cand.split("/"):
            continue
        p = Path(cand)
        try:
            if not p.is_symlink() and p.is_file() and os.access(str(p), os.X_OK):
                return cand
        except OSError:
            continue

    if exigir_real:
        raise ErroPreparo(
            "binário 'agy' não encontrado como arquivo regular executável; "
            "instale o módulo 'agy' ou informe --caminho-agy /caminho/absoluto"
        )
    return "/usr/local/bin/agy"


def gerar_wrapper_remoto(usuario, dono, caminho_agy="/usr/local/bin/agy"):
    """Gera wrapper POSIX /bin/sh auditado em /usr/local/sbin/<usuario>-agy sem $PATH/${HOME}/eval."""
    usuario = validar_usuario(usuario, "usuário remoto")
    dono = validar_usuario(dono, "usuário dono")
    if usuario == dono:
        raise ErroPreparo("usuário remoto e usuário dono precisam ser contas distintas")
    bin_fixo = _validar_caminho_absoluto(caminho_agy, "caminho do binário agy")
    return "\n".join([
        "#!/bin/sh",
        f"# Wrapper auditado gerado pelo preparar.py para executar agy como {dono}",
        "set -eu",
        f'AGY_BIN="{bin_fixo}"',
        'if [ -L "${AGY_BIN}" ] || [ ! -f "${AGY_BIN}" ] || [ ! -x "${AGY_BIN}" ]; then',
        '    echo "ERRO: binario agy invalido ou ausente no caminho fixado" >&2',
        "    exit 127",
        "fi",
        'if [ "$#" -gt 1 ]; then',
        '    echo "ERRO: informe no maximo 1 argumento ou envie o prompt por stdin" >&2',
        "    exit 2",
        'elif [ "$#" -eq 1 ]; then',
        '    PROMPT="$(printf \'%s\' "$1" | head -c 16384)"',
        'elif [ ! -t 0 ]; then',
        '    PROMPT="$(head -c 16384)"',
        "else",
        '    echo "ERRO: informe o prompt via stdin ou argumento unico (ate 16384 bytes)" >&2',
        "    exit 2",
        "fi",
        'if [ -z "${PROMPT}" ]; then',
        '    echo "ERRO: prompt vazio" >&2',
        "    exit 2",
        "fi",
        'TAM=$(printf \'%s\' "${PROMPT}" | wc -c | tr -d " ")',
        'QUEM="${SUDO_USER:-$(id -un 2>/dev/null || echo desconhecido)}"',
        'DATA=$(date -u +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || echo sem-data)',
        f'LOG_VAR="/var/log/{usuario}-agy.log"',
        'if [ ! -L "${LOG_VAR}" ] && [ -w "${LOG_VAR}" ]; then',
        '    printf "%s usuario=%s bytes=%s\\n" "${DATA}" "${QUEM}" "${TAM}" >> "${LOG_VAR}" 2>/dev/null || true',
        "fi",
        'exec "${AGY_BIN}" -p "${PROMPT}" --output-format text',
        "",
    ])


def gerar_sudoers_remoto(usuario, dono):
    """Gera regra mínima de sudoers permitindo somente o wrapper específico como dono."""
    usuario = validar_usuario(usuario, "usuário remoto")
    dono = validar_usuario(dono, "usuário dono")
    if usuario == dono:
        raise ErroPreparo("usuário remoto e usuário dono precisam ser contas distintas")
    wrapper = f"/usr/local/sbin/{usuario}-agy"
    texto = (
        "# Regra minima gerada pelo preparar.py (sem privilegio irrestrito)\n"
        f"{usuario} ALL=({dono}) NOPASSWD: {wrapper}\n"
    )
    validar_sudoers_texto(texto, usuario, dono)
    return texto


def validar_sudoers_texto(conteudo, usuario, dono):
    """Impede regra permissiva (NOPASSWD: ALL, ALL=(ALL), diretivas include ou comando inesperado)."""
    usuario = validar_usuario(usuario, "usuário remoto")
    dono = validar_usuario(dono, "usuário dono")
    esperado = f"{usuario} ALL=({dono}) NOPASSWD: /usr/local/sbin/{usuario}-agy"
    ativas = []
    for linha in conteudo.splitlines():
        limpa = linha.strip()
        if not limpa:
            continue
        if re.match(r"^[#@]\s*include(?:dir)?\b", limpa, re.I):
            raise ErroPreparo(f"diretiva include proibida no sudoers mínimo: {limpa!r}")
        if limpa.startswith("#"):
            continue
        ativas.append(limpa)
    if len(ativas) != 1 or ativas[0] != esperado:
        raise ErroPreparo(f"regra sudoers inválida ou fora do escopo mínimo permitido: {ativas!r}")
    texto_ativo = "\n".join(ativas)
    if re.search(r"ALL\s*=\s*\(\s*ALL", texto_ativo) or re.search(r"NOPASSWD:\s*ALL\b", texto_ativo):
        raise ErroPreparo("regra sudoers ampla demais (NOPASSWD: ALL / ALL=(ALL) bloqueado)")
    return True


def _registrar_changelog_infra(caminho_changelog, usuario, dono):
    """Acrescenta registro datado e comandos exatos de reversão em CHANGELOG_INFRA.md."""
    arq = _validar_destino(caminho_changelog, "arquivo changelog")
    _recusar_symlink_em_arvore(arq.parent, arq)
    agora = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")
    bloco = (
        f"\n## {agora} — Integração remota sem root ({usuario} -> {dono})\n"
        f"- **Criado:** usuário `{usuario}` sem grupo `sudo`, "
        f"`/usr/local/sbin/{usuario}-agy` (`0755`), "
        f"`/etc/sudoers.d/{usuario}` (`0440`, validado com `visudo -cf`), "
        f"log `/var/log/{usuario}-agy.log` (`0640`).\n"
        f"- **Reversão:** `sudo rm -f /etc/sudoers.d/{usuario} /usr/local/sbin/{usuario}-agy "
        f"/var/log/{usuario}-agy.log && sudo userdel -r {usuario}`\n"
    )
    anterior = _ler_texto_seguro(arq, limite=2 * 1024 * 1024, obrigatorio=False)
    existente = (anterior.rstrip() + "\n") if anterior is not None else "# Changelog de Infraestrutura\n"
    _escrever_atomico(arq, existente + bloco, modo=0o600, raiz=arq.parent)


def _verificar_conta_existente_segura(usuario, executor):
    """Se usuário já existe no sistema, exige UID >= 1000 ( != 65534) e zero grupos privilegiados."""
    res_uid = _executar_cmd(["id", "-u", usuario], executor=executor)
    if res_uid.returncode != 0:
        return False  # conta ainda não existe
    uid_str = (res_uid.stdout or "").strip()
    try:
        uid = int(uid_str)
    except ValueError as exc:
        raise ErroPreparo(f"não foi possível validar UID de '{usuario}': {uid_str!r}") from exc
    if uid < 1000 or uid == 65534:
        raise ErroPreparo(f"recusado: conta existente '{usuario}' tem UID privilegiado/sistema ({uid})")

    res_grp = _executar_cmd(["id", "-Gn", usuario], executor=executor)
    if res_grp.returncode != 0:
        raise ErroPreparo(f"não foi possível validar grupos de '{usuario}'")
    grupos = set((res_grp.stdout or "").split())
    proibidos = sorted(grupos & GRUPOS_PRIVILEGIADOS)
    if proibidos:
        raise ErroPreparo(
            f"recusado: conta existente '{usuario}' participa de grupo(s) privilegiado(s): {', '.join(proibidos)}"
        )
    return True


def aplicar_remoto_linux(usuario, dono, chave_ssh, aplicar=False, executor=None,
                         caminho_changelog=None, caminho_agy=None, forcar=False):
    """Planeja ou aplica acesso remoto sem root no Linux, validando visudo -cf antes/depois com rollback."""
    usuario = validar_usuario(usuario, "usuário remoto")
    dono = validar_usuario(dono, "usuário dono")
    if usuario == dono:
        raise ErroPreparo("usuário remoto e usuário dono precisam ser contas distintas")
    chave_limpa = validar_chave_ssh(chave_ssh) if chave_ssh else None

    wrapper_path = f"/usr/local/sbin/{usuario}-agy"
    sudoers_path = f"/etc/sudoers.d/{usuario}"
    log_path = f"/var/log/{usuario}-agy.log"
    ssh_base = Path("/home") / usuario
    ssh_dir = ssh_base / ".ssh"
    auth_keys = ssh_dir / "authorized_keys"
    bin_agy = _resolver_caminho_agy_linux(dono, caminho_agy=caminho_agy, exigir_real=bool(aplicar and executor is None))
    wrapper_txt = gerar_wrapper_remoto(usuario, dono, caminho_agy=bin_agy)
    sudoers_txt = gerar_sudoers_remoto(usuario, dono)
    changelog_dest = Path(caminho_changelog) if caminho_changelog else _changelog_infra_padrao()

    passos_preview = [
        f"1. Pré-validar regra sudoers ({sudoers_path}) com visudo -cf antes de alterar o sistema",
        f"2. Validar/criar usuário {usuario} sem grupo sudo + {ssh_dir} (0700) + authorized_keys (0600)",
        f"3. Instalar wrapper fixo {wrapper_path} (0755, AGY_BIN={bin_agy})",
        f"4. Preparar log dedicado {log_path} (0640, dono={dono})",
        f"5. Instalar {sudoers_path} (0440) e revalidar com visudo -cf",
        f"6. Registrar criação e reversão em {changelog_dest}",
    ]
    reversao = (
        f"sudo rm -f {sudoers_path} {wrapper_path} {log_path} && sudo userdel -r {usuario}"
    )

    if not aplicar:
        dizer(f"[remoto] Simulação Linux ({usuario} -> {dono}): nada alterado.")
        for p in passos_preview:
            dizer(f"  {p}")
        dizer(f"  Regra sudoers prevista: {usuario} ALL=({dono}) NOPASSWD: {wrapper_path}")
        dizer(f"  Reversão planejada: {reversao}")
        return {"aplicado": False, "passos": passos_preview, "reversao": reversao}

    if not chave_limpa:
        raise ErroPreparo("chave pública SSH obrigatória para aplicar acesso remoto Linux (--chave-remota-arquivo)")

    sudo_bin = _perfil.resolver_programa("sudo") if executor is None else "sudo"
    if not sudo_bin:
        raise ErroPreparo("comando sudo não encontrado no PATH")

    def rodar_sudo(args):
        res = _executar_cmd([sudo_bin] + list(args), executor=executor)
        if res.returncode != 0:
            detalhe = (res.stderr or res.stdout or "").strip()
            raise ErroPreparo(f"falha em sudo {' '.join(args[:3])}: {detalhe}")
        return res

    def recusar_symlink_remoto(caminho_str):
        res_link = _executar_cmd([sudo_bin, "test", "-L", str(caminho_str)], executor=executor)
        if res_link.returncode == 0:
            raise ErroPreparo(f"recusado: destino remoto é link simbólico ({caminho_str})")

    # 1. Pré-validação completa antes de criar conta ou gravar arquivos no sistema
    usuario_existia = _verificar_conta_existente_segura(usuario, executor)
    for alvo_check in (str(ssh_base), str(ssh_dir), str(auth_keys), wrapper_path, log_path, sudoers_path):
        recusar_symlink_remoto(alvo_check)
    if usuario_existia and not forcar:
        res_exists = _executar_cmd([sudo_bin, "test", "-e", str(auth_keys)], executor=executor)
        if res_exists.returncode == 0:
            raise ErroPreparo(
                f"{auth_keys} já existe para conta '{usuario}'; recusei sobrescrever sem --forcar"
            )

    criou_usuario = False
    criou_auth_keys = False
    arquivos_criados = []

    with tempfile.TemporaryDirectory(prefix="kit-remoto-") as td:
        tmp_dir = Path(td)
        tmp_key = tmp_dir / "authorized_keys"
        tmp_wrapper = tmp_dir / f"{usuario}-agy"
        tmp_sudoers = tmp_dir / f"sudoers-{usuario}"
        _escrever_atomico(tmp_key, chave_limpa + "\n", modo=0o600, raiz=tmp_dir)
        _escrever_atomico(tmp_wrapper, wrapper_txt, modo=0o700, raiz=tmp_dir)
        _escrever_atomico(tmp_sudoers, sudoers_txt, modo=0o440, raiz=tmp_dir)

        res_pre = _executar_cmd([sudo_bin, "visudo", "-cf", str(tmp_sudoers)], executor=executor)
        if res_pre.returncode != 0:
            raise ErroPreparo(f"visudo -cf recusou regra temporária: {(res_pre.stderr or res_pre.stdout).strip()}")

        try:
            if not usuario_existia:
                rodar_sudo(["adduser", "--disabled-password", "--gecos", "", usuario])
                criou_usuario = True
            for alvo_check in (str(ssh_base), str(ssh_dir), str(auth_keys)):
                recusar_symlink_remoto(alvo_check)
            rodar_sudo(["install", "-d", "-m", "700", "-o", usuario, "-g", usuario, str(ssh_dir)])
            rodar_sudo(["install", "-m", "600", "-o", usuario, "-g", usuario, str(tmp_key), str(auth_keys)])
            if not usuario_existia:
                criou_auth_keys = True
            rodar_sudo(["install", "-d", "-m", "755", "/usr/local/sbin"])
            recusar_symlink_remoto(wrapper_path)
            rodar_sudo(["install", "-m", "755", "-o", "root", "-g", "root", str(tmp_wrapper), wrapper_path])
            arquivos_criados.append(wrapper_path)
            recusar_symlink_remoto(log_path)
            rodar_sudo(["install", "-m", "640", "-o", dono, "-g", dono, "/dev/null", log_path])
            arquivos_criados.append(log_path)
            recusar_symlink_remoto(sudoers_path)
            rodar_sudo(["install", "-m", "440", "-o", "root", "-g", "root", str(tmp_sudoers), sudoers_path])
            arquivos_criados.append(sudoers_path)

            res_pos = _executar_cmd([sudo_bin, "visudo", "-cf", sudoers_path], executor=executor)
            if res_pos.returncode != 0:
                raise ErroPreparo(f"visudo -cf falhou em {sudoers_path}")
        except Exception as exc:
            falhas_rb = []
            for arq_rb in reversed(arquivos_criados):
                r_rm = _executar_cmd([sudo_bin, "rm", "-f", arq_rb], executor=executor)
                if r_rm.returncode != 0:
                    falhas_rb.append(f"rm -f {arq_rb}")
            if criou_auth_keys:
                _executar_cmd([sudo_bin, "rm", "-f", str(auth_keys)], executor=executor)
            if criou_usuario:
                r_del = _executar_cmd([sudo_bin, "userdel", "-r", usuario], executor=executor)
                if r_del.returncode != 0:
                    falhas_rb.append(f"userdel -r {usuario}")
            msg_rb = (
                "rollback completo executado"
                if not falhas_rb
                else f"ALERTA: rollback parcial, falharam: {', '.join(falhas_rb)}"
            )
            raise ErroPreparo(f"{exc}; {msg_rb}") from exc

    _registrar_changelog_infra(changelog_dest, usuario, dono)
    dizer(f"[remoto] Aplicado para usuário {usuario} (executa wrapper como {dono}). Reversão em {changelog_dest}.")
    return {"aplicado": True, "reversao": reversao, "changelog": str(changelog_dest)}


def instrucoes_remoto_windows(usuario):
    """Imprime passo a passo orientado para acesso remoto sem privilégio admin no Windows."""
    usuario = validar_usuario(usuario, "usuário remoto")
    dizer(f"[remoto] Windows detectado: contas locais NÃO são alteradas automaticamente ({usuario}).")
    dizer("  1. Use OpenSSH Server (opcional do Windows) ou ponte via Google Drive/Tailscale para a máquina.")
    dizer("  2. Crie tarefa agendada ou usuário padrão sem grupo Administradores rodando apenas comandos de leitura.")
    dizer("  3. Para automação segura do Antigravity, mantenha o agy disponível no PATH do usuário dono.")


# ---------- Espelho ~/.gemini/ ----------

def conteudo_espelho_gemini(destino_claude):
    """Conteúdo genérico do espelho ~/.gemini/config/rules/kit-v4-espelho.md."""
    return "\n".join([
        "# Espelho do Kit v4 (gerado pelo preparar.py)",
        "",
        "Esta máquina usa o Kit v4 como fonte única de método, agentes e travas.",
        f"- Regras principais e conduta do dono: `{destino_claude}/CLAUDE.md`",
        f"- Catálogo de papéis: `{destino_claude}/agents/`",
        f"- Skills de trabalho: `{destino_claude}/skills/`",
        f"- Consulta zero-token de projetos e frentes: `python3 {destino_claude}/kit/kit.py projetos`",
        f"- Conferência de integridade: `python3 {destino_claude}/kit/kit.py conferir`",
        "",
        "## Regras operacionais do espelho",
        "- Não duplique regras de negócio nem segredos neste arquivo: consulte o `CLAUDE.md` do Kit v4.",
        "- Dados locais da máquina permanecem isolados em `local/` e `rules/` (nunca versionados no repositório público).",
        "",
    ])


def preparar_espelho_gemini(destino_gemini, destino_claude, aplicar=False):
    """Simula ou cria o espelho do Kit v4 em <destino_gemini>/config/rules/kit-v4-espelho.md com backup."""
    raiz_gem = _validar_destino(destino_gemini, "destino-gemini")
    raiz_cla = _validar_destino(destino_claude, "destino-claude")
    alvo = raiz_gem / "config" / "rules" / NOME_REGRA_GEMINI
    _recusar_symlink_em_arvore(raiz_gem, alvo)

    novo_txt = conteudo_espelho_gemini(raiz_cla.as_posix())
    atual_txt = _ler_texto_seguro(alvo, limite=256 * 1024, obrigatorio=False)
    backup_criado = None

    if atual_txt == novo_txt:
        dizer(f"[gemini] Já está em dia: {alvo}")
        return {"estado": "igual", "caminho": str(alvo), "backup": None}

    estado = "substitui" if atual_txt is not None else "cria"
    if not aplicar:
        dizer(f"[gemini] Simulação: {estado} espelho em {alvo} (com backup .bak se já existir).")
        return {"estado": estado, "caminho": str(alvo), "backup": None}

    if atual_txt is not None:
        carimbo = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_criado = alvo.with_name(f"{alvo.name}.bak-{carimbo}")
        _recusar_symlink_em_arvore(raiz_gem, backup_criado)
        _escrever_atomico(backup_criado, atual_txt, modo=0o600, raiz=raiz_gem)

    _escrever_atomico(alvo, novo_txt, modo=0o600, raiz=raiz_gem)
    dizer(f"[gemini] Aplicado espelho em {alvo}" + (f" (backup: {backup_criado})" if backup_criado else ""))
    return {"estado": estado, "caminho": str(alvo), "backup": str(backup_criado) if backup_criado else None}


# ---------- Kit v4 (delega ao instalar.py) ----------

def _canal_para_instalar(canal_pedido=None):
    """Escolhe canal válido para repassar ao instalar.py mesmo em branch de feature."""
    canal = (canal_pedido or os.environ.get("KIT_CANAL") or "").strip()
    if canal:
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,40}", canal):
            raise ErroPreparo(f"canal inválido: {canal!r}")
        return canal
    git_bin = _perfil.resolver_programa("git", sistema=sistema_atual())
    if git_bin:
        try:
            r = _executar_cmd([git_bin, "-C", str(REPO), "rev-parse", "--abbrev-ref", "HEAD"], timeout=5)
            ramo = (r.stdout or "").strip()
            if ramo and ramo != "HEAD" and re.fullmatch(r"[A-Za-z0-9._-]{1,40}", ramo):
                return ramo
        except (OSError, subprocess.TimeoutExpired):
            pass
    try:
        versao = (REPO / "VERSAO").read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        versao = ""
    return "v4" if versao.startswith("4.") else "main"


def executar_modulo_kit(destino_claude, aplicar=False, canal=None, executor=None):
    """Executa sempre simulação do instalar.py e só aplica quando aplicar=True."""
    instalador = REPO / "instalar.py"
    if not instalador.is_file():
        raise ErroPreparo(f"instalar.py não encontrado em {REPO}")
    canal_efetivo = _canal_para_instalar(canal)
    base_cmd = [
        sys.executable, "-X", "utf8", str(instalador),
        "--destino", str(destino_claude),
        "--canal", canal_efetivo,
    ]

    dizer(f"[kit] Executando simulação via instalar.py em {destino_claude}...")
    sim = _executar_cmd(base_cmd, timeout=60, executor=executor)
    if sim.stdout:
        dizer(sim.stdout.rstrip())
    if sim.stderr:
        dizer(sim.stderr.rstrip())
    if sim.returncode != 0:
        raise ErroPreparo(f"simulação do instalar.py retornou código {sim.returncode}")

    if not aplicar:
        return {"aplicado": False, "returncode": sim.returncode}

    dizer(f"[kit] Aplicando Kit v4 via instalar.py --aplicar em {destino_claude}...")
    ap = _executar_cmd(base_cmd + ["--aplicar"], timeout=120, executor=executor)
    if ap.stdout:
        dizer(ap.stdout.rstrip())
    if ap.stderr:
        dizer(ap.stderr.rstrip())
    if ap.returncode != 0:
        raise ErroPreparo(f"instalar.py --aplicar retornou código {ap.returncode}")
    return {"aplicado": True, "returncode": ap.returncode}


# ---------- Instaladores externos (claude, agy, tailscale, backup) ----------

class _SomenteHttpsRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Recusa redirecionamento para fora de HTTPS em downloads oficiais."""

    max_redirecionamentos = 5

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not str(newurl).startswith("https://"):
            raise ErroPreparo(f"redirecionamento não-HTTPS recusado: {newurl}")
        cont = getattr(req, "_kit_redirs", 0) + 1
        if cont > self.max_redirecionamentos:
            raise ErroPreparo("excesso de redirecionamentos HTTPS")
        nova = super().redirect_request(req, fp, code, msg, headers, newurl)
        if nova is not None:
            nova._kit_redirs = cont
        return nova


def _baixar_script_https(url, destino_arq, executor=None):
    """Baixa script oficial HTTPS até LIMITE_DOWNLOAD_BYTES sem redirecionamento HTTP nem shell."""
    if not url.startswith("https://"):
        raise ErroPreparo(f"URL recusada (somente HTTPS permitido): {url}")
    destino_arq = Path(destino_arq)
    curl_bin = _perfil.resolver_programa("curl", sistema=sistema_atual())
    if curl_bin and executor is None:
        res = _executar_cmd([
            curl_bin, "-fsSL", "--proto", "=https", "--tlsv1.2",
            "--max-redirs", "5", "--max-filesize", str(LIMITE_DOWNLOAD_BYTES),
            "-o", str(destino_arq), url,
        ], timeout=120)
        if res.returncode != 0:
            try:
                destino_arq.unlink()
            except OSError:
                pass
            raise ErroPreparo(f"falha ao baixar {url} com curl: {(res.stderr or res.stdout).strip()}")
        try:
            if destino_arq.is_symlink() or not destino_arq.is_file():
                raise ErroPreparo(f"arquivo baixado inválido: {destino_arq}")
            tam = destino_arq.stat().st_size
        except OSError as exc:
            raise ErroPreparo(f"erro ao conferir arquivo baixado ({url}): {exc}") from exc
        if tam <= 0 or tam > LIMITE_DOWNLOAD_BYTES:
            try:
                destino_arq.unlink()
            except OSError:
                pass
            raise ErroPreparo(f"tamanho baixado inválido ({tam} bytes) de {url}")
        _chmod_seguro(destino_arq, 0o600)
        return destino_arq

    opener = urllib.request.build_opener(_SomenteHttpsRedirectHandler())
    req = urllib.request.Request(url, headers={"User-Agent": "claude-kit-preparar/1.0"})
    try:
        with opener.open(req, timeout=60) as resp:
            url_final = resp.geturl()
            if not str(url_final).startswith("https://"):
                raise ErroPreparo(f"resposta veio de URL não-HTTPS: {url_final}")
            dados = resp.read(LIMITE_DOWNLOAD_BYTES + 1)
    except urllib.error.URLError as exc:
        raise ErroPreparo(f"falha ao baixar {url}: {exc}") from exc
    if not dados or len(dados) > LIMITE_DOWNLOAD_BYTES:
        raise ErroPreparo(f"download inválido ou maior que {LIMITE_DOWNLOAD_BYTES} bytes: {url}")
    try:
        conteudo_txt = dados.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise ErroPreparo(f"instalador baixado não está em UTF-8 válido ({url}): {exc}") from exc
    _escrever_atomico(destino_arq, conteudo_txt, modo=0o600)
    return destino_arq


def executar_instalador_oficial(nome, url_posix, url_windows, aplicar=False, forcar=False,
                                sistema=None, executor=None, verificador=None, home=None):
    """Mostra comando oficial ou baixa para arquivo temporário e executa diretamente sem shell intermediário."""
    sistema = sistema or sistema_atual()
    bin_atual, fora_path = _resolver_binario_local(nome, sistema=sistema, home=home)
    if bin_atual and not forcar:
        saude = verificador(nome, bin_atual) if verificador else verificar_binario_saude(nome, bin_atual)
        if saude["ok"]:
            detalhe = f" ({saude['versao']})" if saude["versao"] else ""
            dizer(f"[{nome}] Já instalado em {bin_atual}{detalhe} (use --forcar para reinstalar).")
            if fora_path:
                dizer(f"  [AVISO] {bin_atual} está fora do PATH. Use [5] Corrigir PATH para rodar '{nome}' direto.")
            return {"instalado": True, "pulado": True, "fora_do_path": fora_path}
        dizer(f"[{nome}] AVISO: binário em {bin_atual} falhou na checagem: {saude['diagnostico']}")

    eh_win = sistema == "Windows"
    url = url_windows if eh_win else url_posix
    if eh_win:
        comando_preview = f"irm {url} | iex"
    else:
        comando_preview = f"curl -fsSL {url} | bash"

    if not aplicar:
        dizer(f"[{nome}] Simulação ({sistema}): comando oficial previsto -> {comando_preview}")
        return {"instalado": False, "comando": comando_preview}

    with tempfile.TemporaryDirectory(prefix=f"kit-{nome}-") as td:
        if eh_win:
            ps = _perfil.resolver_programa("powershell", sistema="Windows")
            if not ps:
                raise ErroPreparo("PowerShell não encontrado no PATH")
            arq = Path(td) / f"instalar-{nome}.ps1"
            _baixar_script_https(url, arq, executor=executor)
            cmd = [ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(arq)]
        else:
            shell_bin = _perfil.resolver_programa("bash", sistema=sistema) or _perfil.resolver_programa("sh", sistema=sistema)
            if not shell_bin:
                raise ErroPreparo("nem bash nem sh encontrados no PATH para executar instalador")
            arq = Path(td) / f"instalar-{nome}.sh"
            _baixar_script_https(url, arq, executor=executor)
            cmd = [shell_bin, str(arq)]
        res = _executar_cmd(cmd, timeout=300, executor=executor)
        for canal_txt in (res.stdout, res.stderr):
            for linha in _limpar_saida_instalador(canal_txt, nome):
                dizer(f"  {linha}")
        if res.returncode != 0:
            bruto = "\n".join(p for p in (res.stdout, res.stderr) if p).lower()
            if nome == "agy" and (
                res.returncode in (-4, 132)
                or any(tok in bruto for tok in ("pclmul", "sigill", "illegal instruction", "instrução ilegal"))
            ):
                raise ErroPreparo(
                    "instalador oficial de agy falhou por instrução de CPU ausente (pclmul/SIGILL). "
                    "Em VM (ex.: Proxmox VE/KVM), troque o tipo de CPU para 'host' ou 'x86-64-v3', "
                    "reinicie a VM e use [3] Reinstalar agy."
                )
            raise ErroPreparo(f"instalador oficial de {nome} falhou (código {res.returncode})")

    bin_novo, fora_path_novo = _resolver_binario_local(nome, sistema=sistema, home=home)
    if verificador is not None or bin_novo:
        saude_nova = verificador(nome, bin_novo) if verificador else verificar_binario_saude(nome, bin_novo)
        if not saude_nova["ok"]:
            raise ErroPreparo(
                f"{nome} foi extraído em {bin_novo or 'disco'}, mas falhou na verificação: {saude_nova['diagnostico']}"
            )
        if bin_novo:
            dizer(f"[{nome}] Instalado e verificado em {bin_novo} ({saude_nova['versao'] or 'ok'}).")
        if fora_path_novo:
            dizer(
                f"  [AVISO] {bin_novo} está fora do PATH atual. Escolha [5] Corrigir PATH "
                "ou rode: export PATH=\"$HOME/.local/bin:$PATH\""
            )
    dizer("")
    return {"instalado": True, "pulado": False, "fora_do_path": fora_path_novo}


def executar_modulo_prerequisitos(diagnostico, aplicar=False, sistema=None, executor=None, destino_claude="~/.claude"):
    """Exibe estado das ferramentas e instala pacotes essenciais ausentes no Linux com ok."""
    sistema = sistema or diagnostico.get("sistema") or sistema_atual()
    cabecalho_secao("Pré-requisitos e estado atual")
    for nome, info in diagnostico["ferramentas"].items():
        detalhe = info.get("versao") or info.get("diagnostico") or (info.get("caminho") or "")
        linha_status(nome, info.get("estado", "FALTA"), detalhe)
    linha_status(
        "kit v4",
        "OK" if diagnostico.get("kit_versao_instalada") else "FALTA",
        diagnostico.get("kit_versao_instalada") or f"não instalado em {destino_claude}",
    )
    linha_status(
        "espelho gemini",
        "OK" if diagnostico.get("espelho_gemini_presente") else "FALTA",
        diagnostico.get("espelho_gemini_caminho", ""),
    )
    linha_status(
        "PATH .local/bin",
        "OK" if diagnostico.get("path_local_bin_ok") else "AVISO",
        "ativo na sessão" if diagnostico.get("path_local_bin_ok") else "~/.local/bin ausente do PATH",
    )
    linha_status(
        "atalho curto",
        "OK" if diagnostico.get("atalho_curto_presente") else "FALTA",
        "kit-preparar" if diagnostico.get("atalho_curto_presente") else "use [5] para criar",
    )
    dizer("")

    essenciais = ("git", "curl", "zstd") if sistema == "Linux" else ()
    faltam = [n for n in essenciais if not diagnostico["ferramentas"].get(n, {}).get("presente")]
    if not faltam:
        return {"faltam": [], "aplicado": False}

    if not aplicar:
        dizer(f"[prerequisitos] Simulação (Linux): faltam {', '.join(faltam)} (sudo apt-get install -y {' '.join(faltam)}).")
        return {"faltam": faltam, "aplicado": False}

    apt_bin = "apt-get" if executor is not None else _perfil.resolver_programa("apt-get", sistema=sistema)
    sudo_bin = "sudo" if executor is not None else _perfil.resolver_programa("sudo", sistema=sistema)
    if not apt_bin or not sudo_bin:
        raise ErroPreparo("apt-get ou sudo ausente para instalar pré-requisitos automaticamente")

    res_up = _executar_cmd([sudo_bin, apt_bin, "update"], timeout=300, executor=executor)
    if res_up.returncode != 0:
        raise ErroPreparo(f"falha em apt-get update: {(res_up.stderr or res_up.stdout).strip()}")
    res_in = _executar_cmd([sudo_bin, apt_bin, "install", "-y"] + faltam, timeout=300, executor=executor)
    if res_in.returncode != 0:
        raise ErroPreparo(f"falha ao instalar {' '.join(faltam)}: {(res_in.stderr or res_in.stdout).strip()}")

    resumo = []
    for pkg in faltam:
        caminho_pkg = _perfil.resolver_programa(pkg, sistema=sistema)
        saude = verificar_binario_saude(pkg, caminho_pkg) if caminho_pkg else {"versao": None}
        resumo.append(f"{pkg} ({saude['versao'] or ('presente' if caminho_pkg else 'instalado')})")
    dizer(f"[prerequisitos] Instalado/conferido: {', '.join(resumo)}")
    return {"faltam": [], "aplicado": True}


def executar_modulo_tailscale(aplicar=False, forcar=False, sistema=None, executor=None):
    """Instalação opt-in do cliente Tailscale sem rodar tailscale up nem gravar authkey."""
    sistema = sistema or sistema_atual()
    bin_ts = _perfil.resolver_programa("tailscale", sistema=sistema)
    if bin_ts and not forcar:
        dizer(f"[tailscale] Já instalado em {bin_ts}.")
        return {"instalado": True, "pulado": True}

    if sistema == "Windows":
        cmd = ["winget", "install", "--id", "Tailscale.Tailscale", "--exact", "--source", "winget"]
        if not aplicar:
            dizer(f"[tailscale] Simulação (Windows): {' '.join(cmd)}")
            return {"instalado": False, "comando": " ".join(cmd)}
        winget_bin = _perfil.resolver_programa("winget", sistema="Windows") or "winget"
        res = _executar_cmd([winget_bin] + cmd[1:], timeout=300, executor=executor)
        if res.returncode != 0:
            raise ErroPreparo(f"winget para Tailscale falhou (código {res.returncode})")
        return {"instalado": True, "pulado": False}

    return executar_instalador_oficial(
        "tailscale",
        URLS_OFICIAIS["tailscale_posix"],
        URLS_OFICIAIS["tailscale_posix"],
        aplicar=aplicar,
        forcar=forcar,
        sistema=sistema,
        executor=executor,
    )


def executar_modulo_backup(aplicar=False, sistema=None, executor=None):
    """Verifica rclone e rsync; instala apenas mediante aprovação explícita."""
    sistema = sistema or sistema_atual()
    rclone_bin = _perfil.resolver_programa("rclone", sistema=sistema)
    rsync_bin = _perfil.resolver_programa("rsync", sistema=sistema)
    dizer(f"[backup] rclone: {rclone_bin or 'ausente'} | rsync: {rsync_bin or 'ausente'}")

    faltam = [n for n, p in (("rclone", rclone_bin), ("rsync", rsync_bin)) if not p]
    if not faltam:
        return {"faltam": [], "aplicado": False}

    if sistema == "Windows":
        dizer("[backup] Windows: instale rclone com: winget install --id Rclone.Rclone --exact --source winget")
        if not aplicar:
            return {"faltam": faltam, "aplicado": False}
        if "rclone" in faltam:
            winget_bin = _perfil.resolver_programa("winget", sistema="Windows")
            if winget_bin:
                res = _executar_cmd(
                    [winget_bin, "install", "--id", "Rclone.Rclone", "--exact", "--source", "winget"],
                    timeout=300,
                    executor=executor,
                )
                if res.returncode != 0:
                    raise ErroPreparo(f"winget para rclone falhou (código {res.returncode})")
        rc_pos = _perfil.resolver_programa("rclone", sistema=sistema)
        dizer(f"[backup] Instalado/conferido: rclone ({rc_pos or 'verifique o terminal'})")
        return {"faltam": faltam, "aplicado": True}

    apt_bin = "apt-get" if executor is not None else _perfil.resolver_programa("apt-get", sistema=sistema)
    sudo_bin = "sudo" if executor is not None else _perfil.resolver_programa("sudo", sistema=sistema)
    if not aplicar:
        dizer(f"[backup] Simulação Linux: faltam {', '.join(faltam)} (sudo apt-get install -y {' '.join(faltam)}).")
        return {"faltam": faltam, "aplicado": False}
    if not apt_bin or not sudo_bin:
        raise ErroPreparo("apt-get ou sudo ausente para instalar ferramentas de backup automaticamente")
    res = _executar_cmd([sudo_bin, apt_bin, "install", "-y"] + faltam, timeout=300, executor=executor)
    if res.returncode != 0:
        raise ErroPreparo(f"falha ao instalar {' '.join(faltam)}: {(res.stderr or res.stdout).strip()}")

    rc_pos = _perfil.resolver_programa("rclone", sistema=sistema)
    rs_pos = _perfil.resolver_programa("rsync", sistema=sistema)
    v_rc = (verificar_binario_saude("rclone", rc_pos)["versao"] if rc_pos else None) or ("presente" if rc_pos else "ausente")
    v_rs = (verificar_binario_saude("rsync", rs_pos)["versao"] if rs_pos else None) or ("presente" if rs_pos else "ausente")
    dizer(f"[backup] Instalado/conferido: rclone ({v_rc}) | rsync ({v_rs})")
    if executor is None and (not rc_pos or not rs_pos):
        faltam_pos = [n for n, p in (("rclone", rc_pos), ("rsync", rs_pos)) if not p]
        raise ErroPreparo(f"ferramenta(s) de backup ainda ausente(s) após apt-get: {', '.join(faltam_pos)}")
    return {"faltam": [], "aplicado": True}


# ---------- Checagem segura de Contas ----------

def sanitizar_saida(texto):
    """Mascara qualquer linha com indício de segredo, token, IP, e-mail, telefone ou documento."""
    linhas_limpas = []
    for linha in str(texto or "").splitlines():
        if (
            _perfil._linha_sensivel(linha)
            or RX_SEGREDO_EXTRA.search(linha)
        ):
            linhas_limpas.append("[omitido]")
        else:
            linhas_limpas.append(linha)
    return "\n".join(linhas_limpas)


def _encontrar_rclone_conf(sistema):
    """Retorna Path do rclone.conf se existir (evita que rclone listremotes crie ~/.config/rclone)."""
    candidatos = []
    env_cfg = os.environ.get("RCLONE_CONFIG", "").strip()
    if env_cfg:
        candidatos.append(Path(env_cfg))
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    if xdg:
        candidatos.append(Path(xdg) / "rclone" / "rclone.conf")
    if sistema == "Windows":
        appdata = os.environ.get("APPDATA", "").strip()
        if appdata:
            candidatos.append(Path(appdata) / "rclone" / "rclone.conf")
    home = _home_usuario_atual()
    candidatos.append(home / ".config" / "rclone" / "rclone.conf")
    candidatos.append(home / ".rclone.conf")
    for p in candidatos:
        try:
            if p.is_file() and not p.is_symlink():
                return p
        except OSError:
            continue
    return None


def checar_contas(executor=None, sistema=None):
    """Lê gh auth status (sem --show-token) e rclone listremotes, mascarando dados sensíveis."""
    sistema = sistema or sistema_atual()
    relatorio = {"gh": "gh não instalado", "rclone": "rclone não instalado"}

    gh_bin = "gh" if executor is not None else _perfil.resolver_programa("gh", sistema=sistema)
    if gh_bin:
        try:
            r = _executar_cmd([gh_bin, "auth", "status"], timeout=10, executor=executor)
            bruto = "\n".join(p for p in (r.stdout, r.stderr) if p)
            relatorio["gh"] = sanitizar_saida(bruto) or ("autenticado" if r.returncode == 0 else "não autenticado")
        except (OSError, subprocess.TimeoutExpired) as exc:
            relatorio["gh"] = f"erro ao consultar gh: {exc}"

    rclone_bin = "rclone" if executor is not None else _perfil.resolver_programa("rclone", sistema=sistema)
    if rclone_bin:
        cfg_rclone = None if executor is not None else _encontrar_rclone_conf(sistema)
        if executor is None and cfg_rclone is None:
            relatorio["rclone"] = "(nenhum remote configurado — rclone.conf ausente)"
        else:
            cmd_rc = [rclone_bin, "listremotes"] if executor is not None else [
                rclone_bin, "--config", str(cfg_rclone), "listremotes"
            ]
            try:
                r = _executar_cmd(cmd_rc, timeout=10, executor=executor)
                bruto = "\n".join(p for p in (r.stdout, r.stderr) if p)
                relatorio["rclone"] = sanitizar_saida(bruto) or "(nenhum remote configurado)"
            except (OSError, subprocess.TimeoutExpired) as exc:
                relatorio["rclone"] = f"erro ao consultar rclone: {exc}"

    dizer("[contas] Verificação somente leitura:")
    dizer("  gh auth status:")
    for l in relatorio["gh"].splitlines():
        dizer(f"    {l}")
    dizer("  rclone listremotes:")
    for l in relatorio["rclone"].splitlines():
        dizer(f"    {l}")
    dizer("[contas] Logins interativos manuais após concluir:")
    dizer("  - claude (login da assinatura Claude)")
    dizer("  - agy (login da conta Google/Antigravity)")
    dizer("  - tailscale up (se ativou o Tailscale)")
    dizer("  - Abrir sessão nova do Claude Code e rodar /kit-perfil")
    return relatorio


# ---------- Menu interativo e assistente de logins SSH ----------

def _eh_terminal_interativo():
    """Retorna True apenas quando stdin e stdout estão ligados a um TTY real."""
    try:
        return bool(sys.stdin.isatty() and sys.stdout.isatty())
    except Exception:
        return False


def _imprimir_quadro_menu(titulo, subtitulo, linhas_status, opcoes, selecionado=None):
    borda = "─" * (LARGURA_CAIXA - 2)
    miolo = f" {titulo} "[: LARGURA_CAIXA - 2]
    dizer("")
    dizer(f"┌{borda}┐")
    dizer(f"│{miolo.ljust(LARGURA_CAIXA - 2)}│")
    dizer(f"└{borda}┘")
    if subtitulo:
        dizer(f"  {subtitulo}")
        dizer("")
    for st in linhas_status:
        dizer(f"  {st}")
    if linhas_status:
        dizer("")
    for pos, (tecla, rotulo, detalhe) in enumerate(opcoes):
        seta = ">" if pos == selecionado else " "
        extra = f" — {detalhe}" if detalhe else ""
        dizer(f" {seta} [{tecla}] {rotulo}{extra}")
    dizer("")


def _menu_curses(titulo, subtitulo, linhas_status, opcoes):
    import curses

    def _desenhar(stdscr):
        curses.curs_set(0)
        stdscr.keypad(True)
        tem_cor = False
        if curses.has_colors():
            try:
                curses.start_color()
                curses.use_default_colors()
                curses.init_pair(1, curses.COLOR_CYAN, -1)
                curses.init_pair(2, curses.COLOR_GREEN, -1)
                curses.init_pair(3, curses.COLOR_YELLOW, -1)
                curses.init_pair(4, curses.COLOR_RED, -1)
                curses.init_pair(5, curses.COLOR_BLACK, curses.COLOR_CYAN)
                tem_cor = True
            except curses.error:
                tem_cor = False

        idx = 0
        mapa_teclas = {str(t).lower(): str(t) for t, _, _ in opcoes}
        while True:
            stdscr.erase()
            max_y, max_x = stdscr.getmaxyx()
            if max_y < 14 or max_x < 48:
                raise RuntimeError("terminal pequeno")

            larg = min(LARGURA_CAIXA, max_x - 2)
            miolo = f" {titulo} "[: larg - 2]
            borda = "─" * (larg - 2)
            y = 0
            cor_tit = (curses.color_pair(1) | curses.A_BOLD) if tem_cor else curses.A_BOLD
            stdscr.addnstr(y, 1, f"┌{borda}┐", larg, cor_tit)
            y += 1
            stdscr.addnstr(y, 1, f"│{miolo.ljust(larg - 2)}│", larg, cor_tit)
            y += 1
            stdscr.addnstr(y, 1, f"└{borda}┘", larg, cor_tit)
            y += 1
            if subtitulo and y < max_y - 3:
                stdscr.addnstr(y, 2, subtitulo, max_x - 3, curses.A_DIM)
                y += 2

            for st_linha in linhas_status:
                if y >= max_y - len(opcoes) - 3:
                    break
                cor_st = curses.A_NORMAL
                if tem_cor:
                    if "[OK]" in st_linha:
                        cor_st = curses.color_pair(2)
                    elif "[FALHOU]" in st_linha or "[FALTA]" in st_linha:
                        cor_st = curses.color_pair(4)
                    elif "[PENDENTE]" in st_linha or "[FORA_PATH]" in st_linha or "[AVISO]" in st_linha:
                        cor_st = curses.color_pair(3)
                stdscr.addnstr(y, 2, st_linha, max_x - 3, cor_st)
                y += 1

            y += 1
            for pos, (tecla, rotulo, detalhe) in enumerate(opcoes):
                if y >= max_y - 2:
                    break
                texto_op = f" [{tecla}] {rotulo}" + (f" — {detalhe}" if detalhe else "")
                if pos == idx:
                    attr = (curses.color_pair(5) | curses.A_BOLD) if tem_cor else curses.A_REVERSE
                else:
                    attr = curses.A_NORMAL
                stdscr.addnstr(y, 2, texto_op.ljust(min(larg - 2, max_x - 3)), max_x - 3, attr)
                y += 1

            rodape = " ↑/↓ mover · ENTER confirmar · tecla numérica direto · q sair "
            stdscr.addnstr(max_y - 1, 1, rodape, max_x - 2, curses.A_DIM)
            stdscr.refresh()

            ch = stdscr.getch()
            if ch == curses.KEY_RESIZE:
                continue
            if ch in (curses.KEY_UP, ord("k"), ord("K")):
                idx = (idx - 1) % len(opcoes)
            elif ch in (curses.KEY_DOWN, ord("j"), ord("J")):
                idx = (idx + 1) % len(opcoes)
            elif ch in (10, 13, getattr(curses, "KEY_ENTER", 343)):
                return opcoes[idx][0]
            elif ch in (27, ord("q"), ord("Q")):
                return "0" if "0" in mapa_teclas else opcoes[-1][0]
            elif 0 <= ch <= 255:
                letra = chr(ch).lower()
                if letra in mapa_teclas:
                    return mapa_teclas[letra]

    return curses.wrapper(_desenhar)


def _menu_msvcrt(titulo, subtitulo, linhas_status, opcoes):
    import msvcrt

    idx = 0
    mapa_teclas = {str(t).lower(): str(t) for t, _, _ in opcoes}
    while True:
        sys.stdout.write("\033[2J\033[H")
        _imprimir_quadro_menu(titulo, subtitulo, linhas_status, opcoes, selecionado=idx)
        sys.stdout.flush()
        ch = msvcrt.getwch()
        if ch in ("\xe0", "\x00"):
            ch2 = msvcrt.getwch()
            if ch2 == "H":
                idx = (idx - 1) % len(opcoes)
            elif ch2 == "P":
                idx = (idx + 1) % len(opcoes)
        elif ch in ("\r", "\n"):
            return opcoes[idx][0]
        elif ch in ("\x1b", "q", "Q"):
            return "0" if "0" in mapa_teclas else opcoes[-1][0]
        elif ch.lower() in mapa_teclas:
            return mapa_teclas[ch.lower()]


def _escolher_opcao_menu(titulo, subtitulo, linhas_status, opcoes, sistema=None, entrada_fn=None):
    """Exibe menu interativo com setas (curses/msvcrt) e fallback seguro em texto."""
    sistema = sistema or sistema_atual()
    if entrada_fn is None and _eh_terminal_interativo():
        if sistema != "Windows":
            try:
                return _menu_curses(titulo, subtitulo, linhas_status, opcoes)
            except Exception:
                pass
        else:
            try:
                return _menu_msvcrt(titulo, subtitulo, linhas_status, opcoes)
            except Exception:
                pass

    mapa_teclas = {str(t).lower(): str(t) for t, _, _ in opcoes}
    _imprimir_quadro_menu(titulo, subtitulo, linhas_status, opcoes)
    while True:
        try:
            bruto = entrada_fn("Escolha uma opção: ") if entrada_fn is not None else input("Escolha uma opção: ")
        except (EOFError, KeyboardInterrupt):
            return "0" if "0" in mapa_teclas else opcoes[-1][0]
        limpo = str(bruto or "").strip().lower()
        if limpo in ("q", "sair"):
            return "0" if "0" in mapa_teclas else opcoes[-1][0]
        if limpo in mapa_teclas:
            return mapa_teclas[limpo]
        dizer(f"Opção inválida ({bruto!r}). Digite um dos números mostrados.")


def _ler_pausa_login(prompt, entrada_fn=None):
    try:
        resp = entrada_fn(prompt) if entrada_fn is not None else input(prompt)
        return str(resp or "").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return "q"


def assistente_logins_ssh(destino_claude, destino_gemini, sistema=None, executor_interativo=None,
                          executor_status=None, entrada_fn=None, home=None):
    """Guia os logins interativos via SSH (ENTER abre um serviço por vez; nunca captura senha/token)."""
    sistema = sistema or sistema_atual()
    cabecalho_secao("Assistente de logins via SSH")
    dizer("  Cada etapa explica como autenticar no terminal remoto, abre o login ao apertar")
    dizer("  ENTER (ou 'p' para pular, 'q' para sair) e volta aqui ao terminar.")
    dizer("  Nenhuma senha, código OAuth ou token é capturado ou gravado por este script.")

    diag = detectar_ambiente(destino_claude, destino_gemini, sistema=sistema, executor=executor_status, home=home)
    logins = detectar_status_logins(diag, destino_claude, sistema=sistema, executor=executor_status)
    ferr = diag["ferramentas"]

    def _rodar_login(cmd):
        if executor_interativo is not None:
            return executor_interativo(cmd)
        return subprocess.run(cmd, shell=False)

    # 1. Claude Code
    dizer("")
    dizer("[1/5] Claude Code:")
    cl = ferr["claude"]
    if not cl["presente"]:
        dizer("  Status: AUSENTE. Instale primeiro na opção [1] ou [3] (módulo claude).")
    elif not cl["saudavel"]:
        dizer(f"  Status: FALHOU ({cl['diagnostico']}). Reinstale em [3].")
    else:
        dizer(f"  Status atual: [{logins['claude']}] ({cl['caminho']})")
        dizer("  Como logar via SSH: abra o link exibido no navegador do seu PC,")
        dizer("  copie o código gerado e cole de volta no terminal; depois encerre a sessão para voltar.")
        resp = _ler_pausa_login("  Pressione ENTER para abrir 'claude' (p pular | q sair): ", entrada_fn)
        if resp in ("q", "sair"):
            return {"interrompido": True}
        if resp != "p":
            _rodar_login([cl["caminho"]])

    # 2. Google / Antigravity (agy)
    dizer("")
    dizer("[2/5] Google / Antigravity (agy):")
    ag = ferr["agy"]
    if not ag["presente"]:
        dizer("  Status: AUSENTE. Instale primeiro na opção [1] ou [3] (módulo agy).")
    elif not ag["saudavel"]:
        dizer(f"  Status: FALHOU — {ag['diagnostico']}")
    elif logins["agy"] == "OK":
        dizer("  Status atual: [OK] já autenticado.")
        resp = _ler_pausa_login("  Deseja refazer login mesmo assim? [r para refazer | p/ENTER manter | q sair]: ", entrada_fn)
        if resp in ("q", "sair"):
            return {"interrompido": True}
        if resp == "r":
            _rodar_login([ag["caminho"], "login", "--no-browser"])
    else:
        dizer(f"  Status atual: [{logins['agy']}] ({ag['caminho']})")
        dizer("  Como logar via SSH: será exibida uma URL; abra no navegador do seu PC,")
        dizer("  faça login no Google e cole o código de autorização de volta aqui.")
        resp = _ler_pausa_login("  Pressione ENTER para abrir 'agy login --no-browser' (p pular | q sair): ", entrada_fn)
        if resp in ("q", "sair"):
            return {"interrompido": True}
        if resp != "p":
            _rodar_login([ag["caminho"], "login", "--no-browser"])

    # 3. Tailscale
    dizer("")
    dizer("[3/5] Tailscale:")
    ts = ferr["tailscale"]
    if not ts["presente"]:
        dizer("  Status: AUSENTE. Instale antes na opção [1] ou [3] (módulo tailscale).")
    elif logins["tailscale"] == "OK":
        dizer("  Status atual: [OK] conectado na rede Tailscale.")
    else:
        dizer(f"  Status atual: [{logins['tailscale']}] ({ts['caminho']})")
        if sistema != "Windows":
            sudo_bin = "sudo" if executor_interativo is not None else _perfil.resolver_programa("sudo")
            if not sudo_bin:
                dizer("  Aviso: comando 'sudo' não encontrado no PATH seguro; autentique manualmente se necessário.")
            else:
                dizer("  Como autenticar via SSH: 'sudo tailscale up' exibe o link de login desta máquina.")
                resp = _ler_pausa_login("  Confirmar 'sudo tailscale up'? [s para abrir | p/ENTER pular | q sair]: ", entrada_fn)
                if resp in ("q", "sair"):
                    return {"interrompido": True}
                if resp in ("s", "sim"):
                    _rodar_login([sudo_bin, ts["caminho"], "up"])
        else:
            dizer("  Como autenticar: 'tailscale up' abre/exibe o link de login da rede.")
            resp = _ler_pausa_login("  Pressione ENTER para abrir 'tailscale up' (p pular | q sair): ", entrada_fn)
            if resp in ("q", "sair"):
                return {"interrompido": True}
            if resp != "p":
                _rodar_login([ts["caminho"], "up"])

    # 4. GitHub CLI (gh)
    dizer("")
    dizer("[4/5] GitHub CLI (gh):")
    gh = ferr["gh"]
    if not gh["presente"]:
        dizer("  Status: AUSENTE (opcional; no Linux instale com: sudo apt install -y gh).")
    elif logins["gh"] == "OK":
        dizer("  Status atual: [OK] autenticado no GitHub.")
    else:
        dizer("  Status atual: [PENDENTE]")
        resp = _ler_pausa_login("  Pressione ENTER para abrir 'gh auth login' (p pular | q sair): ", entrada_fn)
        if resp in ("q", "sair"):
            return {"interrompido": True}
        if resp != "p":
            _rodar_login([gh["caminho"], "auth", "login"])

    # 5. rclone
    dizer("")
    dizer("[5/5] rclone (backup externo):")
    rc = ferr["rclone"]
    if not rc["presente"]:
        dizer("  Status: AUSENTE (instale com módulo backup na opção [3]).")
    else:
        dizer(f"  Status atual: [{logins['rclone']}]")
        if str(logins["rclone"]).startswith("PENDENTE"):
            dizer("  Dica SSH (Google Drive): abra um túnel SSH no navegador do seu PC antes de autenticar:")
            dizer("    ssh -L 53682:127.0.0.1:53682 <usuario>@<host>")
            resp = _ler_pausa_login("  Pressione ENTER para abrir 'rclone config' (p pular | q sair): ", entrada_fn)
            if resp in ("q", "sair"):
                return {"interrompido": True}
            if resp != "p":
                _rodar_login([rc["caminho"], "config"])

    perfil_md = Path(destino_claude) / "local" / "perfil.md"
    dizer("")
    if not perfil_md.is_file():
        dizer("  Passo final: abra uma sessão nova do Claude Code nesta máquina e rode /kit-perfil.")
    else:
        dizer("  Perfil local encontrado em ~/.claude/local/perfil.md.")
    return {"interrompido": False, "logins": logins}


# ---------- Fluxo CLI e execução de módulos ----------

def _resolver_modulos(texto_modulos, nao_interativo):
    if texto_modulos:
        pedidos = [m.strip().lower() for m in texto_modulos.split(",") if m.strip()]
        invalidos = [m for m in pedidos if m not in MODULOS_ORDEM]
        if invalidos:
            raise ErroPreparo(f"módulo(s) desconhecido(s): {', '.join(invalidos)}")
        return [m for m in MODULOS_ORDEM if m in pedidos]
    if nao_interativo:
        return list(MODULOS_PADRAO_NAO_INTERATIVO)
    return list(MODULOS_ORDEM)


def _obter_chave_ssh(args, nao_interativo):
    if args.chave_remota_arquivo:
        return ler_chave_ssh_arquivo(args.chave_remota_arquivo)
    if nao_interativo or not getattr(args, "aplicar", False):
        return None
    try:
        digitada = input("Cole a chave pública SSH (ou ENTER para cancelar): ").strip()
    except EOFError:
        return None
    return validar_chave_ssh(digitada) if digitada else None


def _executar_modulo_individual(mod, args, destino_claude, destino_gemini, sistema,
                                aplicar=False, forcar=False, diagnostico=None, confirmar_cada=True,
                                entrada_fn=None, home=None):
    """Executa um único módulo com confirmação explícita quando aplicar=True."""
    if mod == "prerequisitos":
        diag = diagnostico or detectar_ambiente(destino_claude, destino_gemini, sistema=sistema, home=home)
        faltam = [
            n for n in (("git", "curl", "zstd") if sistema == "Linux" else ())
            if not diag["ferramentas"].get(n, {}).get("presente")
        ]
        aplicar_pr = False
        if aplicar and faltam:
            if confirmar_cada:
                aplicar_pr = _confirmar(
                    f"[prerequisitos] Usar sudo (apt-get) para instalar ausentes ({', '.join(faltam)})?",
                    padrao=False,
                    nao_interativo=args.nao_interativo,
                    autorizado=args.aceitar_sudo,
                    entrada_fn=entrada_fn,
                )
            else:
                aplicar_pr = True
        return executar_modulo_prerequisitos(
            diag, aplicar=aplicar_pr, sistema=sistema, destino_claude=destino_claude
        )

    if mod in ("claude", "agy"):
        eh_aplicar = False
        if aplicar:
            url = URLS_OFICIAIS[f"{mod}_{'windows' if sistema == 'Windows' else 'posix'}"]
            if confirmar_cada:
                eh_aplicar = _confirmar(
                    f"[{mod}] Baixar e executar instalador oficial ({url})?",
                    padrao=False,
                    nao_interativo=args.nao_interativo,
                    autorizado=args.aceitar_externos,
                    entrada_fn=entrada_fn,
                )
                if not eh_aplicar:
                    dizer(f"[{mod}] Pulado por falta de confirmação.")
                    return {"instalado": False, "pulado": True}
            else:
                eh_aplicar = True
        return executar_instalador_oficial(
            mod,
            URLS_OFICIAIS[f"{mod}_posix"],
            URLS_OFICIAIS[f"{mod}_windows"],
            aplicar=eh_aplicar,
            forcar=forcar,
            sistema=sistema,
            home=home,
        )

    if mod == "kit":
        aplicar_kit = False
        if aplicar:
            aplicar_kit = _confirmar(
                f"[kit] Aplicar instalação/atualização do Kit v4 em {destino_claude}?",
                padrao=True,
                nao_interativo=args.nao_interativo,
                autorizado=True,
                entrada_fn=entrada_fn,
            ) if confirmar_cada else True
        return executar_modulo_kit(destino_claude, aplicar=aplicar_kit, canal=args.canal)

    if mod == "gemini":
        aplicar_gem = False
        if aplicar:
            aplicar_gem = _confirmar(
                f"[gemini] Criar/atualizar espelho em {destino_gemini}/config/rules/{NOME_REGRA_GEMINI}?",
                padrao=True,
                nao_interativo=args.nao_interativo,
                autorizado=True,
                entrada_fn=entrada_fn,
            ) if confirmar_cada else True
        return preparar_espelho_gemini(destino_gemini, destino_claude, aplicar=aplicar_gem)

    if mod == "remoto":
        usuario_rem = validar_usuario(args.usuario_remoto, "usuário remoto")
        if sistema == "Windows":
            instrucoes_remoto_windows(usuario_rem)
            return {"aplicado": False}
        dono_padrao = args.usuario_dono or getpass.getuser()
        dono = validar_usuario(dono_padrao, "usuário dono")
        aplicar_rem = False
        if aplicar:
            aplicar_rem = _confirmar(
                f"[remoto] Usar sudo para criar usuário '{usuario_rem}' (sem grupo sudo) e regra mínima sudoers.d?",
                padrao=False,
                nao_interativo=args.nao_interativo,
                autorizado=args.aceitar_sudo,
                entrada_fn=entrada_fn,
            ) if confirmar_cada else True
        chave = None
        if aplicar_rem:
            if args.chave_remota_arquivo:
                chave = ler_chave_ssh_arquivo(args.chave_remota_arquivo)
            elif not args.nao_interativo:
                try:
                    prompt_k = "Cole a chave pública SSH (ou ENTER para cancelar): "
                    digitada = (entrada_fn(prompt_k) if entrada_fn is not None else input(prompt_k)).strip()
                except EOFError:
                    digitada = ""
                chave = validar_chave_ssh(digitada) if digitada else None
        elif args.chave_remota_arquivo:
            chave = ler_chave_ssh_arquivo(args.chave_remota_arquivo)
        return aplicar_remoto_linux(
            usuario_rem,
            dono,
            chave,
            aplicar=aplicar_rem,
            caminho_changelog=args.arquivo_changelog,
            caminho_agy=args.caminho_agy,
            forcar=forcar,
        )

    if mod == "tailscale":
        aplicar_ts = False
        if aplicar:
            aplicar_ts = _confirmar(
                "[tailscale] Instalar cliente Tailscale oficial (sem rodar tailscale up)?",
                padrao=False,
                nao_interativo=args.nao_interativo,
                autorizado=args.aceitar_externos,
                entrada_fn=entrada_fn,
            ) if confirmar_cada else True
            if not aplicar_ts:
                dizer("[tailscale] Pulado.")
                return {"instalado": False, "pulado": True}
        return executar_modulo_tailscale(aplicar=aplicar_ts, forcar=forcar, sistema=sistema)

    if mod == "backup":
        aplicar_bk = False
        if aplicar:
            pergunta_bk = (
                "[backup] Usar sudo (apt-get) para instalar ferramentas de backup ausentes (rclone/rsync)?"
                if sistema != "Windows"
                else "[backup] Instalar ferramentas de backup ausentes (rclone via winget)?"
            )
            autorizado_bk = args.aceitar_externos and (sistema == "Windows" or args.aceitar_sudo)
            aplicar_bk = _confirmar(
                pergunta_bk,
                padrao=False,
                nao_interativo=args.nao_interativo,
                autorizado=autorizado_bk,
                entrada_fn=entrada_fn,
            ) if confirmar_cada else True
        return executar_modulo_backup(aplicar=aplicar_bk, sistema=sistema)

    if mod == "contas":
        return checar_contas(sistema=sistema)

    raise ErroPreparo(f"módulo desconhecido: {mod}")


def _executar_fluxo_modulos(args, destino_claude, destino_gemini, modulos, aplicar=False, forcar=False,
                            entrada_fn=None, home=None):
    sistema = sistema_atual()
    modo_txt = "APLICAR" if aplicar else "SIMULAÇÃO (nada será alterado)"
    dizer(f"=== Preparador do Kit v4 [{modo_txt}] | Sistema: {sistema} ===")
    dizer(f"Módulos selecionados: {', '.join(modulos)}")

    diagnostico = detectar_ambiente(destino_claude, destino_gemini, sistema=sistema, home=home)
    modulos_externos = ("claude", "agy", "tailscale", "backup")
    if aplicar and args.nao_interativo:
        precisa_ext = [m for m in modulos if m in modulos_externos]
        if precisa_ext and not args.aceitar_externos:
            raise ErroPreparo(
                f"--aplicar com --nao-interativo exige --aceitar-externos para: {', '.join(precisa_ext)}"
            )
        if "remoto" in modulos and sistema != "Windows" and not args.aceitar_sudo:
            raise ErroPreparo("--aplicar com --nao-interativo em 'remoto' (Linux) exige --aceitar-sudo")
        if "backup" in modulos and sistema != "Windows" and not args.aceitar_sudo:
            raise ErroPreparo("--aplicar com --nao-interativo em 'backup' (Linux) exige --aceitar-sudo")

    total = len(modulos)
    for idx, mod in enumerate(modulos, 1):
        if mod != "prerequisitos":
            cabecalho_secao(f"Módulo: {mod}", passo=idx, total=total)
        _executar_modulo_individual(
            mod,
            args,
            destino_claude,
            destino_gemini,
            sistema,
            aplicar=aplicar,
            forcar=forcar,
            diagnostico=diagnostico if mod == "prerequisitos" else None,
            confirmar_cada=True,
            entrada_fn=entrada_fn,
            home=home,
        )

    if not aplicar:
        dizer("Simulação concluída: nenhum arquivo, conta ou pacote foi alterado.")
    return 0


def _resumo_status_menu(diagnostico, logins, sistema):
    ferr = diagnostico["ferramentas"]
    versao_kit_arq = REPO / "VERSAO"
    try:
        versao_repo = versao_kit_arq.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        versao_repo = "v4"

    linhas = [
        f"Sistema: {sistema} | Versão pacote: {versao_repo} | Kit local: {diagnostico['kit_versao_instalada'] or 'ausente'}",
        f"claude: [{ferr['claude']['estado']}] {ferr['claude']['versao'] or ''} | login: [{logins['claude']}]".strip(),
        f"agy:    [{ferr['agy']['estado']}] {ferr['agy']['versao'] or ferr['agy']['diagnostico'] or ''} | login: [{logins['agy']}]".strip(),
        f"rede:   tailscale [{ferr['tailscale']['estado']}/{logins['tailscale']}] | PATH ~/.local/bin [{'OK' if diagnostico['path_local_bin_ok'] else 'FALTA'}] | kit-preparar [{'OK' if diagnostico['atalho_curto_presente'] else 'FALTA'}]",
    ]
    return linhas


def _submenu_reinstalar(args, destino_claude, destino_gemini, sistema, entrada_fn=None, home=None):
    diag = detectar_ambiente(destino_claude, destino_gemini, sistema=sistema, home=home)
    ferr = diag["ferramentas"]
    itens = ("prerequisitos", "claude", "agy", "kit", "gemini", "remoto", "tailscale", "backup")
    opcoes = []
    for i, mod in enumerate(itens, 1):
        if mod == "kit":
            est = f"OK ({diag['kit_versao_instalada']})" if diag["kit_versao_instalada"] else "FALTA"
        elif mod == "gemini":
            est = "OK" if diag["espelho_gemini_presente"] else "FALTA"
        elif mod in ("prerequisitos", "remoto", "backup"):
            est = "CONFERIR/APLICAR"
        else:
            info = ferr[mod]
            est = f"{info['estado']} — REINSTALAR" if info["estado"] == "FALHOU" else info["estado"]
        opcoes.append((str(i), mod, est))
    opcoes.append(("0", "Voltar ao menu principal", ""))

    escolha = _escolher_opcao_menu(
        "Instalar ou Reinstalar Item Específico",
        "Itens com [FALHOU] são forçados automaticamente ao confirmar.",
        [],
        opcoes,
        sistema=sistema,
        entrada_fn=entrada_fn,
    )
    if escolha == "0":
        return
    mod = itens[int(escolha) - 1]
    eh_reinstalar = bool(mod in ferr and ferr[mod]["presente"])
    acao_txt = "REINSTALAR (forçado)" if eh_reinstalar else "instalar/aplicar"
    if not _confirmar(f"[{mod}] Confirmar {acao_txt} o módulo '{mod}'?", padrao=False, entrada_fn=entrada_fn):
        dizer(f"[{mod}] Cancelado.")
        return
    args_copia = argparse.Namespace(**vars(args))
    args_copia.nao_interativo = False
    args_copia.aplicar = True
    try:
        _executar_modulo_individual(
            mod,
            args_copia,
            destino_claude,
            destino_gemini,
            sistema,
            aplicar=True,
            forcar=eh_reinstalar or getattr(args, "forcar", False),
            diagnostico=diag if mod == "prerequisitos" else None,
            confirmar_cada=True,
            entrada_fn=entrada_fn,
            home=home,
        )
    except ErroPreparo as exc:
        dizer(f"[ERRO] {exc}")


def menu_interativo(args, destino_claude=None, destino_gemini=None, entrada_fn=None,
                    executor_interativo=None, home=None):
    """Abre menu principal estilo massgrave.dev (setas + teclas) retornando sempre ao menu após cada ação."""
    sistema = sistema_atual()
    destino_claude = _validar_destino(destino_claude or args.destino_claude or _destino_claude_padrao(), "destino-claude")
    destino_gemini = _validar_destino(destino_gemini or args.destino_gemini or _destino_gemini_padrao(), "destino-gemini")

    opcoes = [
        ("1", "Instalação guiada completa", "instala o que falta, passo a passo com s/N"),
        ("2", "Assistente de logins via SSH", "1 ENTER por serviço: Claude, Google/agy, Tailscale, gh, rclone"),
        ("3", "Instalar ou REINSTALAR item", "detecta falhas/pendentes e permite forçar"),
        ("4", "Diagnóstico da máquina e contas", "somente leitura: versões, erros e logins"),
        ("5", "Corrigir PATH e atalho curto", "~/.local/bin no ~/.bashrc + comando 'kit-preparar'"),
        ("6", "Simulação completa", "mostra tudo sem alterar arquivos nem pacotes"),
        ("0", "Sair", ""),
    ]

    while True:
        diag = detectar_ambiente(destino_claude, destino_gemini, sistema=sistema, home=home)
        logins = detectar_status_logins(diag, destino_claude, sistema=sistema)
        linhas_st = _resumo_status_menu(diag, logins, sistema)
        escolha = _escolher_opcao_menu(
            "Preparador Kit v4 — Menu Principal",
            "Use ↑/↓ + ENTER ou digite o número da opção:",
            linhas_st,
            opcoes,
            sistema=sistema,
            entrada_fn=entrada_fn,
        )
        if escolha == "0":
            dizer("Encerrado.")
            return 0

        if escolha == "1":
            try:
                _executar_fluxo_modulos(
                    args, destino_claude, destino_gemini, list(MODULOS_ORDEM),
                    aplicar=True, forcar=getattr(args, "forcar", False),
                    entrada_fn=entrada_fn, home=home,
                )
                diag_pos = detectar_ambiente(destino_claude, destino_gemini, sistema=sistema, home=home)
                if not diag_pos["path_local_bin_ok"] or not diag_pos["atalho_curto_presente"]:
                    garantir_path_local_bin(aplicar=False, sistema=sistema, home=home)
                    instalar_atalho_curto(aplicar=False, sistema=sistema, home=home)
                    if _confirmar(
                        "Configurar PATH (~/.local/bin) e criar o comando curto 'kit-preparar' agora?",
                        padrao=False,
                        entrada_fn=entrada_fn,
                    ):
                        garantir_path_local_bin(aplicar=True, sistema=sistema, home=home)
                        instalar_atalho_curto(aplicar=True, sistema=sistema, home=home)
                if _confirmar(
                    "Abrir o Assistente de logins via SSH agora (1 ENTER por serviço)?",
                    padrao=True,
                    entrada_fn=entrada_fn,
                ):
                    assistente_logins_ssh(
                        destino_claude, destino_gemini, sistema=sistema,
                        executor_interativo=executor_interativo, entrada_fn=entrada_fn, home=home
                    )
            except ErroPreparo as exc:
                dizer(f"[ERRO] {exc}")
        elif escolha == "2":
            assistente_logins_ssh(
                destino_claude, destino_gemini, sistema=sistema,
                executor_interativo=executor_interativo, entrada_fn=entrada_fn, home=home
            )
        elif escolha == "3":
            _submenu_reinstalar(args, destino_claude, destino_gemini, sistema, entrada_fn=entrada_fn, home=home)
        elif escolha == "4":
            diag_d = detectar_ambiente(destino_claude, destino_gemini, sistema=sistema, home=home)
            executar_modulo_prerequisitos(diag_d, aplicar=False, sistema=sistema, destino_claude=destino_claude)
            checar_contas(sistema=sistema)
        elif escolha == "5":
            try:
                garantir_path_local_bin(aplicar=False, sistema=sistema, home=home)
                instalar_atalho_curto(aplicar=False, sistema=sistema, home=home)
                if _confirmar(
                    "Aplicar ajuste de PATH no ~/.bashrc e criar comando 'kit-preparar' agora?",
                    padrao=False,
                    entrada_fn=entrada_fn,
                ):
                    garantir_path_local_bin(aplicar=True, sistema=sistema, home=home)
                    instalar_atalho_curto(aplicar=True, sistema=sistema, home=home)
            except ErroPreparo as exc:
                dizer(f"[ERRO] {exc}")
        elif escolha == "6":
            _executar_fluxo_modulos(
                args, destino_claude, destino_gemini, list(MODULOS_ORDEM),
                aplicar=False, forcar=getattr(args, "forcar", False),
                entrada_fn=entrada_fn, home=home,
            )

        _ler_pausa_login("\nPressione ENTER para voltar ao menu... ", entrada_fn)


def _principal(args):
    sistema = sistema_atual()
    destino_claude = _validar_destino(
        args.destino_claude or _destino_claude_padrao(), "destino-claude"
    )
    destino_gemini = _validar_destino(
        args.destino_gemini or _destino_gemini_padrao(), "destino-gemini"
    )

    if getattr(args, "logins", False):
        assistente_logins_ssh(destino_claude, destino_gemini, sistema=sistema)
        return 0

    abrir_menu = bool(
        getattr(args, "menu", False)
        or (
            not getattr(args, "simular", False)
            and not args.nao_interativo
            and not args.aplicar
            and not args.modulos
            and not getattr(args, "reinstalar", None)
            and _eh_terminal_interativo()
        )
    )
    if abrir_menu:
        return menu_interativo(args, destino_claude=destino_claude, destino_gemini=destino_gemini)

    if getattr(args, "reinstalar", None):
        modulos = [args.reinstalar]
        forcar = True
    else:
        modulos = _resolver_modulos(args.modulos, args.nao_interativo)
        forcar = args.forcar

    aplicar = False if getattr(args, "simular", False) else args.aplicar
    return _executar_fluxo_modulos(args, destino_claude, destino_gemini, modulos, aplicar=aplicar, forcar=forcar)


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="preparar.py",
        description="Preparador guiado de máquina limpa para Claude Code, Antigravity (agy) e Kit v4.",
    )
    ap.add_argument("--aplicar", action="store_true", help="executa alterações confirmadas (sem isto, apenas simula)")
    ap.add_argument("--simular", action="store_true", help="força simulação linear sem abrir o menu interativo")
    ap.add_argument("--menu", action="store_true", help="abre o menu interativo estilo massgrave.dev")
    ap.add_argument("--logins", action="store_true", help="abre diretamente o assistente guiado de logins via SSH")
    ap.add_argument("--reinstalar", choices=MODULOS_ORDEM, help="força reinstalação de um módulo específico")
    ap.add_argument("--modulos", help=f"lista separada por vírgula ({','.join(MODULOS_ORDEM)})")
    ap.add_argument("--nao-interativo", action="store_true", help="não faz perguntas no terminal")
    ap.add_argument("--destino-claude", help="pasta do Claude (padrão: CLAUDE_CONFIG_DIR ou ~/.claude)")
    ap.add_argument("--canal", help="canal passado ao instalar.py (padrão: branch atual, KIT_CANAL ou v4/main)")
    ap.add_argument("--destino-gemini", help="pasta do Gemini/Antigravity (padrão: ~/.gemini)")
    ap.add_argument("--usuario-remoto", default="remoto", help="conta Linux sem root para acesso remoto (padrão: remoto)")
    ap.add_argument("--usuario-dono", help="conta dona que executa o agy via wrapper (padrão: usuário atual)")
    ap.add_argument("--caminho-agy", help="caminho absoluto fixo do binário agy gravado no wrapper")
    ap.add_argument("--chave-remota-arquivo", help="caminho de arquivo local com chave pública SSH")
    ap.add_argument("--arquivo-changelog", help="caminho do CHANGELOG_INFRA.md (padrão: ~/docs/CHANGELOG_INFRA.md)")
    ap.add_argument("--forcar", action="store_true", help="reinstala ferramentas externas mesmo se já estiverem no PATH")
    ap.add_argument("--aceitar-externos", action="store_true", help="autoriza instaladores externos em modo --nao-interativo")
    ap.add_argument(
        "--aceitar-sudo",
        action="store_true",
        help="autoriza comandos sudo em prerequisitos, remoto e backup (Linux) em modo --nao-interativo",
    )
    args = ap.parse_args(argv)
    try:
        return _principal(args)
    except ErroPreparo as exc:
        dizer(f"Parei: {exc}")
        return 2


if __name__ == "__main__":
    for _f in (sys.stdout, sys.stderr):
        try:
            _f.reconfigure(encoding="utf-8")
        except Exception:
            pass
    sys.exit(main())
