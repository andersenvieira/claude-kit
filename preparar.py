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


class ErroPreparo(Exception):
    """Erro de validação, confirmação ou execução do preparador."""


def dizer(texto=""):
    """Imprime linha de forma segura no stdout atual."""
    print(texto)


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


def _versao_binario(caminho_bin):
    """Lê primeira linha da versão de um binário em modo somente leitura."""
    if not caminho_bin:
        return None
    try:
        r = _executar_cmd([caminho_bin, "--version"], timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return "instalado (versão não respondeu)"
    if r.returncode != 0:
        return "instalado"
    linha = (r.stdout or r.stderr or "").strip().splitlines()
    return linha[0][:80] if linha else "instalado"


def detectar_ambiente(destino_claude, destino_gemini, sistema=None):
    """Inspeciona SO, executáveis instalados e estado local do Kit v4 sem alterar nada."""
    sistema = sistema or sistema_atual()
    ferramentas = {}
    for nome in ("git", "python3", "py", "curl", "gh", "rclone", "rsync", "tailscale", "claude", "agy"):
        bin_path = _perfil.resolver_programa(nome, sistema=sistema)
        ferramentas[nome] = {
            "caminho": bin_path,
            "presente": bool(bin_path),
            "versao": _versao_binario(bin_path) if nome in ("git", "claude", "agy", "tailscale") and bin_path else None,
        }

    versao_kit = None
    arq_versao = Path(destino_claude) / "kit-versao"
    try:
        if arq_versao.is_file() and not arq_versao.is_symlink():
            versao_kit = arq_versao.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        versao_kit = None

    espelho_path = Path(destino_gemini) / "config" / "rules" / NOME_REGRA_GEMINI
    return {
        "sistema": sistema,
        "ferramentas": ferramentas,
        "kit_versao_instalada": versao_kit,
        "espelho_gemini_presente": espelho_path.is_file(),
        "espelho_gemini_caminho": str(espelho_path),
    }


def _confirmar(pergunta, padrao=False, nao_interativo=False, autorizado=False):
    """Exige confirmação explícita. Em modo não-interativo exige flag de autorização."""
    if nao_interativo:
        return bool(autorizado)
    sufixo = "S/n" if padrao else "s/N"
    try:
        resp = input(f"{pergunta} [{sufixo}]: ").strip().lower()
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
    _escrever_atomico(destino_arq, dados.decode("utf-8", errors="strict"), modo=0o600)
    return destino_arq


def executar_instalador_oficial(nome, url_posix, url_windows, aplicar=False, forcar=False,
                                sistema=None, executor=None):
    """Mostra comando oficial ou baixa para arquivo temporário e executa diretamente sem shell intermediário."""
    sistema = sistema or sistema_atual()
    bin_atual = _perfil.resolver_programa(nome, sistema=sistema)
    if bin_atual and not forcar:
        dizer(f"[{nome}] Já instalado em {bin_atual} (use --forcar para reinstalar).")
        return {"instalado": True, "pulado": True}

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
            arq = Path(td) / f"instalar-{nome}.ps1"
            _baixar_script_https(url, arq, executor=executor)
            ps = _perfil.resolver_programa("powershell", sistema="Windows")
            cmd = [ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(arq)]
        else:
            arq = Path(td) / f"instalar-{nome}.sh"
            _baixar_script_https(url, arq, executor=executor)
            shell_bin = _perfil.resolver_programa("bash", sistema=sistema) or _perfil.resolver_programa("sh", sistema=sistema)
            if not shell_bin:
                raise ErroPreparo("nem bash nem sh encontrados no PATH para executar instalador")
            cmd = [shell_bin, str(arq)]
        res = _executar_cmd(cmd, timeout=300, executor=executor)
        if res.stdout:
            dizer(res.stdout.rstrip())
        if res.stderr:
            dizer(res.stderr.rstrip())
        if res.returncode != 0:
            raise ErroPreparo(f"instalador oficial de {nome} falhou (código {res.returncode})")
    return {"instalado": True, "pulado": False}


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
        return {"faltam": faltam, "aplicado": True}

    apt_bin = _perfil.resolver_programa("apt-get", sistema=sistema)
    sudo_bin = _perfil.resolver_programa("sudo", sistema=sistema)
    if not aplicar:
        dizer(f"[backup] Simulação Linux: faltam {', '.join(faltam)} (sudo apt-get install -y {' '.join(faltam)}).")
        return {"faltam": faltam, "aplicado": False}
    if not apt_bin or not sudo_bin:
        raise ErroPreparo("apt-get ou sudo ausente para instalar ferramentas de backup automaticamente")
    res = _executar_cmd([sudo_bin, apt_bin, "install", "-y"] + faltam, timeout=300, executor=executor)
    if res.returncode != 0:
        raise ErroPreparo(f"falha ao instalar {' '.join(faltam)}: {(res.stderr or res.stdout).strip()}")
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


# ---------- Fluxo CLI ----------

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
    if nao_interativo or not args.aplicar:
        return None
    try:
        digitada = input("Cole a chave pública SSH (ou ENTER para cancelar): ").strip()
    except EOFError:
        return None
    return validar_chave_ssh(digitada) if digitada else None


def _principal(args):
    sistema = sistema_atual()
    destino_claude = _validar_destino(
        args.destino_claude or _destino_claude_padrao(), "destino-claude"
    )
    destino_gemini = _validar_destino(
        args.destino_gemini or _destino_gemini_padrao(), "destino-gemini"
    )
    modulos = _resolver_modulos(args.modulos, args.nao_interativo)

    modo_txt = "APLICAR" if args.aplicar else "SIMULAÇÃO (nada será alterado)"
    dizer(f"=== Preparador do Kit v4 [{modo_txt}] | Sistema: {sistema} ===")
    dizer(f"Módulos selecionados: {', '.join(modulos)}")

    diagnostico = detectar_ambiente(destino_claude, destino_gemini, sistema=sistema)
    if "prerequisitos" in modulos:
        dizer("[prerequisitos] Ferramentas detectadas:")
        for nome, info in diagnostico["ferramentas"].items():
            status = info["versao"] or ("ok" if info["presente"] else "ausente")
            dizer(f"  - {nome}: {status}")
        dizer(f"  - kit instalado em {destino_claude}: {diagnostico['kit_versao_instalada'] or 'não instalado'}")

    modulos_externos = ("claude", "agy", "tailscale", "backup")
    if args.aplicar and args.nao_interativo:
        precisa_ext = [m for m in modulos if m in modulos_externos]
        if precisa_ext and not args.aceitar_externos:
            raise ErroPreparo(
                f"--aplicar com --nao-interativo exige --aceitar-externos para: {', '.join(precisa_ext)}"
            )
        if "remoto" in modulos and sistema != "Windows" and not args.aceitar_sudo:
            raise ErroPreparo("--aplicar com --nao-interativo em 'remoto' (Linux) exige --aceitar-sudo")
        if "backup" in modulos and sistema != "Windows" and not args.aceitar_sudo:
            raise ErroPreparo("--aplicar com --nao-interativo em 'backup' (Linux) exige --aceitar-sudo")

    for mod in ("claude", "agy"):
        if mod not in modulos:
            continue
        eh_aplicar = False
        if args.aplicar:
            url = URLS_OFICIAIS[f"{mod}_{'windows' if sistema == 'Windows' else 'posix'}"]
            eh_aplicar = _confirmar(
                f"[{mod}] Baixar e executar instalador oficial ({url})?",
                padrao=False,
                nao_interativo=args.nao_interativo,
                autorizado=args.aceitar_externos,
            )
            if not eh_aplicar:
                dizer(f"[{mod}] Pulado por falta de confirmação.")
                continue
        executar_instalador_oficial(
            mod,
            URLS_OFICIAIS[f"{mod}_posix"],
            URLS_OFICIAIS[f"{mod}_windows"],
            aplicar=eh_aplicar,
            forcar=args.forcar,
            sistema=sistema,
        )

    if "kit" in modulos:
        aplicar_kit = False
        if args.aplicar:
            aplicar_kit = _confirmar(
                f"[kit] Aplicar instalação/atualização do Kit v4 em {destino_claude}?",
                padrao=True,
                nao_interativo=args.nao_interativo,
                autorizado=True,
            )
        executar_modulo_kit(destino_claude, aplicar=aplicar_kit, canal=args.canal)

    if "gemini" in modulos:
        aplicar_gem = False
        if args.aplicar:
            aplicar_gem = _confirmar(
                f"[gemini] Criar/atualizar espelho em {destino_gemini}/config/rules/{NOME_REGRA_GEMINI}?",
                padrao=True,
                nao_interativo=args.nao_interativo,
                autorizado=True,
            )
        preparar_espelho_gemini(destino_gemini, destino_claude, aplicar=aplicar_gem)

    if "remoto" in modulos:
        usuario_rem = validar_usuario(args.usuario_remoto, "usuário remoto")
        if sistema == "Windows":
            instrucoes_remoto_windows(usuario_rem)
        else:
            dono_padrao = args.usuario_dono or getpass.getuser()
            dono = validar_usuario(dono_padrao, "usuário dono")
            aplicar_rem = False
            if args.aplicar:
                aplicar_rem = _confirmar(
                    f"[remoto] Usar sudo para criar usuário '{usuario_rem}' (sem grupo sudo) e regra mínima sudoers.d?",
                    padrao=False,
                    nao_interativo=args.nao_interativo,
                    autorizado=args.aceitar_sudo,
                )
            chave = _obter_chave_ssh(args, args.nao_interativo) if aplicar_rem else (
                ler_chave_ssh_arquivo(args.chave_remota_arquivo) if args.chave_remota_arquivo else None
            )
            aplicar_remoto_linux(
                usuario_rem,
                dono,
                chave,
                aplicar=aplicar_rem,
                caminho_changelog=args.arquivo_changelog,
                caminho_agy=args.caminho_agy,
                forcar=args.forcar,
            )

    if "tailscale" in modulos:
        aplicar_ts = False
        if args.aplicar:
            aplicar_ts = _confirmar(
                "[tailscale] Instalar cliente Tailscale oficial (sem rodar tailscale up)?",
                padrao=False,
                nao_interativo=args.nao_interativo,
                autorizado=args.aceitar_externos,
            )
            if not aplicar_ts:
                dizer("[tailscale] Pulado.")
            else:
                executar_modulo_tailscale(aplicar=True, forcar=args.forcar, sistema=sistema)
        else:
            executar_modulo_tailscale(aplicar=False, forcar=args.forcar, sistema=sistema)

    if "backup" in modulos:
        aplicar_bk = False
        if args.aplicar:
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
            )
        executar_modulo_backup(aplicar=aplicar_bk, sistema=sistema)

    if "contas" in modulos:
        checar_contas(sistema=sistema)

    if not args.aplicar:
        dizer("Simulação concluída: nenhum arquivo, conta ou pacote foi alterado.")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="preparar.py",
        description="Preparador guiado de máquina limpa para Claude Code, Antigravity (agy) e Kit v4.",
    )
    ap.add_argument("--aplicar", action="store_true", help="executa alterações confirmadas (sem isto, apenas simula)")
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
    ap.add_argument("--aceitar-sudo", action="store_true", help="autoriza comandos sudo no módulo remoto em modo --nao-interativo")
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
