#!/usr/bin/env python3
"""Perfil local do ambiente: coleta SO LEITURA, mostra tudo e so grava depois do ok do dono.

Grava duas pecas (e so este script escreve nelas; o instalador nunca):
- rules/maquina.md  (sempre carregado; no maximo 8 linhas: apelido, quem opera, quem aprova, ponteiro);
- local/perfil.md   (lido sob demanda: sistema, servicos, portas, containers, projetos, agendamentos so a contagem).

Uso:
  perfil.py                 mostra a proposta; em terminal interativo pergunta apelido, quem opera e quem aprova
                            (ja com proposta) e pergunta se grava; sem terminal (Claude) so mostra.
  perfil.py --gravar        o ok ja foi dado (use depois de perguntar ao dono): grava.
  perfil.py --resumo        junta a secao "Regras desta maquina" do CLAUDE.md (achada pelo titulo), os titulos do
                            indice da memoria e os projetos com docs/situacao.md.
  --apelido X --operador Y --aprovador Z   respostas sem perguntar.
  --substituir              com --gravar: se o arquivo ja existe, guarda copia .bak-<data> e troca.
Arquivo que ja existe NUNCA e sobrescrito sem --substituir: sai local/perfil-proposto.md (ou maquina-proposto.md,
tambem em local/, porque tudo em rules/ carrega sozinho) e o diff aparece na tela.

Nunca coleta: .env, chaves SSH, credenciais, historico do shell, variaveis de ambiente, linha de comando de
processo, conteudo do crontab (so a contagem), IP/MAC, endereco de quem conecta, arquivos do Zabbix, banco, cliente.
Linha com senha/token/key/secret/password ou IP vira [omitido] antes de gravar.

Linux e Windows: no Windows os equivalentes sao Get-Service/sc query, netstat -ano (sem PID e sem endereco),
schtasks (so a contagem). Onde o sistema nao tem o comando, o item fica "nao coletado" (nunca falha).
Windows sem CIM/WMI (quebrado em algumas maquinas): versao do sistema por sys.getwindowsversion(), dominio por .NET
(so "sim"/"nao"). netstat/sc/schtasks saem na pagina de codigo OEM (cp850 no Brasil) e sao decodificados como tal;
PowerShell sai em UTF-8. Nunca grava nome de usuario, de dominio nem endereco: do nome da maquina fica so o 1o rotulo."""
import argparse
import difflib
import ipaddress
import codecs
import ntpath
import os
import re
import socket
import subprocess
import sys
from datetime import datetime
from pathlib import Path

SENSIVEL = re.compile(r"senha|token|key|secret|passw|chave|credencia|credential|passphrase|e-?mail"
                      r"|(?<![a-z])(?:pass|pwd)(?![a-z])", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# telefone: com DDI/DDD (+55 11 91234-5678, (11) 91234-5678, 11 91234-5678) ou 8-9 digitos com hifen/espaco/ponto
# (3333-4444). Data (2026-12-16), versao (4.0.1), hora, porta e build (22631) nao casam.
TELEFONE = re.compile(r"(?<![\w.])(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,3}\)\s?|\d{2,3}\s)?\d{4,5}[\s.-]\d{4}(?![\w.-]*\d)")
# CPF (com ou sem pontos) e qualquer sequencia de 10 ou mais digitos (CPF, CNPJ, telefone corrido, cartao)
DOCUMENTO = re.compile(r"(?<![\w.])\d{3}\.\d{3}\.\d{3}-\d{2}(?![\w.])|(?<!\d)\d{10,}(?!\d)")
IPV4 = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")
IPV6 = re.compile(r"(?<![\w:])(?:(?:[0-9a-fA-F]{1,4}:){7}[0-9a-fA-F]{1,4}|[0-9a-fA-F:]*::[0-9a-fA-F:]*)(?![\w:])")
IP_COM_TRACO = re.compile(r"(?<!\d)\d{1,3}-\d{1,3}-\d{1,3}-\d{1,3}(?!\d)")
RX_NOME_PASTA = re.compile(r"[\w.-]{1,60}")
RX_NOME = re.compile(r"[\w .,'()-]+")
OMITIDO = "[omitido]"
LIMITE_LISTA = 120
MOTIVO = {
    "servicos": "sem systemd/PowerShell ou sem permissão",
    "portas": "ss/netstat indisponível",
    "containers": "docker ausente ou sem permissão",
    "agendamentos": "crontab/schtasks indisponível",
}


# ---------- filtro ----------

def parece_ip(texto):
    t = str(texto or "").strip().strip("[]")
    try:
        ipaddress.ip_address(t)
        return True
    except ValueError:
        pass
    return bool(IPV4.search(t) or IPV6.search(t) or IP_COM_TRACO.search(t))


def _linha_sensivel(linha):
    return bool(SENSIVEL.search(linha) or IPV4.search(linha) or IPV6.search(linha) or EMAIL.search(linha)
                or TELEFONE.search(linha) or DOCUMENTO.search(linha))


def filtrar(texto):
    """(texto filtrado, n de linhas omitidas). A linha inteira vira [omitido] (o marcador de lista fica)."""
    saida, n = [], 0
    for linha in str(texto).split("\n"):
        if _linha_sensivel(linha):
            m = re.match(r"^(\s*(?:[-*]|\d+\.)\s+)", linha)
            saida.append((m.group(1) if m else "") + OMITIDO)
            n += 1
        else:
            saida.append(linha)
    return "\n".join(saida), n


def limpar_nome(texto):
    """Apelido/nome de pessoa: texto curto e simples, sem segredo. Invalido: None."""
    if not isinstance(texto, str):
        return None
    t = " ".join(texto.split())[:60].strip()
    if not t or not RX_NOME.fullmatch(t) or any(ord(c) < 32 for c in t):
        return None
    if _linha_sensivel(t) or parece_ip(t):
        return None
    return t


def _item(valor):
    """Item de lista (servico, porta, container): se casar com o filtro, vira [omitido]."""
    return OMITIDO if _linha_sensivel(str(valor)) else str(valor)


# ---------- comandos por sistema (so leitura) ----------

PS_UTF8 = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
# netstat, sc e schtasks escrevem na pagina de codigo OEM do console (cp850 no Brasil), nao em UTF-8 nem ANSI.
PROGRAMAS_OEM = ("netstat", "sc", "schtasks", "nltest", "hostname")


def sistema_atual():
    """Sem o modulo platform: no Windows ele consulta o WMI (Python 3.12+), que em algumas maquinas esta quebrado."""
    if os.name == "nt":
        return "Windows"
    try:
        return os.uname().sysname or "Linux"
    except (AttributeError, OSError):
        return "Linux"


def comandos(sistema):
    if sistema == "Windows":
        return {
            "servicos": ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                         PS_UTF8 + "Get-Service | Where-Object { $_.Status -eq 'Running' } | ForEach-Object { $_.Name }"],
            "servicos_alt": ["sc", "query"],
            "portas": ["netstat", "-ano", "-p", "TCP"],
            "containers": ["docker", "ps", "--format", "{{.Names}}"],
            "agendamentos": ["schtasks", "/query", "/fo", "csv", "/nh"],
            # so "sim" ou "nao": o nome do dominio nao sai do comando
            "dominio": ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                        PS_UTF8 + "if ([System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties()"
                        ".DomainName) { 'sim' } else { 'nao' }"],
        }
    return {
        "servicos": ["systemctl", "list-units", "--type=service", "--state=running", "--no-legend", "--plain"],
        "portas": ["ss", "-ltnH"],
        "containers": ["docker", "ps", "--format", "{{.Names}}"],
        "agendamentos": ["crontab", "-l"],
    }


def _oem():
    """Pagina de codigo OEM do console (GetOEMCP); sem ctypes/Windows, cp850."""
    try:
        import ctypes
        return f"cp{int(ctypes.windll.kernel32.GetOEMCP())}"
    except Exception:
        return "cp850"


def codificacao_de(programa, sistema):
    """Codificacao da saida de um programa: PowerShell (com o prefixo PS_UTF8) em UTF-8; os nativos do Windows em OEM."""
    nome = os.path.basename(str(programa)).lower()
    if nome.endswith(".exe"):
        nome = nome[:-4]
    if sistema == "Windows":
        if nome in ("powershell", "pwsh"):
            return "utf-8-sig"  # o .NET pode pôr um BOM no começo da saída
        if nome in PROGRAMAS_OEM:
            return _oem()
    return "utf-8"


def decodificar(dados, codificacao):
    """bytes -> texto. Nunca levanta: codificacao desconhecida cai em latin-1; byte invalido vira '?'."""
    if not isinstance(dados, (bytes, bytearray)):
        return str(dados or "")
    try:
        codecs.lookup(codificacao or "utf-8")
    except (LookupError, TypeError):
        codificacao = "latin-1"
    return bytes(dados).decode(codificacao or "utf-8", errors="replace")


# Programas do Windows que ficam em %SystemRoot%\System32: chamados SEMPRE por caminho completo, nunca por nome
# (nome solto deixaria o Windows achar um netstat.exe plantado na pasta atual).
_SYSTEM32 = {"netstat": "netstat.exe", "sc": "sc.exe", "schtasks": "schtasks.exe", "nltest": "nltest.exe",
             "hostname": "hostname.exe", "powershell": r"WindowsPowerShell\v1.0\powershell.exe"}
RX_NOME_PROGRAMA = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,40}")
_EXTENSOES_WINDOWS = (".exe", ".com", ".cmd", ".bat")


def resolver_programa(nome, sistema=None, env=None, cwd=None):
    """Caminho do programa a rodar, ou None (nao achou / nome estranho). Nunca procura na pasta atual.
    Windows: netstat, sc, schtasks, powershell... vao por %SystemRoot%\\System32 (sem checar se existe: se faltar, a
    execucao falha e a fonte fica 'nao coletada'). Outros (git, claude, docker...): so pastas ABSOLUTAS do PATH,
    sem entrada vazia, '.' nem a propria pasta atual."""
    sistema = sistema or sistema_atual()
    env = env if env is not None else {k: os.environ[k] for k in ("PATH", "SystemRoot", "windir") if k in os.environ}
    if not isinstance(nome, str) or not RX_NOME_PROGRAMA.fullmatch(nome):
        return None
    windows = sistema == "Windows"
    base = nome[:-4] if windows and nome.lower().endswith(".exe") else nome
    if windows and base.lower() in _SYSTEM32:
        raiz = env.get("SystemRoot") or env.get("windir") or "C:\\Windows"
        return ntpath.join(raiz, "System32", _SYSTEM32[base.lower()])
    try:
        atual = os.path.normcase(os.path.abspath(cwd if cwd is not None else os.getcwd()))
    except OSError:
        atual = None
    tem_ext = windows and nome.lower().endswith(_EXTENSOES_WINDOWS)
    nomes = [nome] if (not windows or tem_ext) else [nome + e for e in _EXTENSOES_WINDOWS]
    for pasta in str(env.get("PATH") or "").split(os.pathsep):
        pasta = pasta.strip().strip('"')
        if not pasta or not os.path.isabs(pasta) or os.path.normcase(os.path.abspath(pasta)) == atual:
            continue
        for n in nomes:
            candidato = os.path.join(pasta, n)
            if os.path.isfile(candidato) and (windows or os.access(candidato, os.X_OK)):
                return candidato
    return None


def _executar(args, timeout=5, sistema=None):
    """Roda 1 comando de leitura, sem shell. Qualquer falha devolve None."""
    sistema = sistema or sistema_atual()
    codificacao = codificacao_de(args[0], sistema)
    exe = resolver_programa(args[0], sistema)
    if exe is None:
        return None
    try:
        p = subprocess.run([exe] + list(args[1:]), capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL, shell=False)
    except Exception:
        return None
    if p.returncode != 0:
        return None
    return decodificar(p.stdout, codificacao)


# ---------- leitura da saida dos comandos ----------

def _linhas(saida):
    return [l.strip() for l in str(saida or "").replace("\r", "").split("\n") if l.strip()]


def servicos_systemd(saida):
    nomes = set()
    for l in _linhas(saida):
        nome = l.split()[0]
        if nome.endswith(".service"):
            # servico modelo "nome@instancia": a instancia pode ser o login de alguem
            nomes.add(re.sub(r"@.*", "@*", nome[: -len(".service")]))
    return sorted(nomes)


def servicos_powershell(saida):
    return sorted({l for l in _linhas(saida) if len(l) <= 80})


def servicos_sc(saida):
    nomes, atual = set(), None
    for l in _linhas(saida):
        m = re.match(r"SERVICE_NAME:\s*(.+)$", l)
        if m:
            atual = m.group(1).strip()
            continue
        m = re.match(r"STATE\s*:\s*(\d+)", l)
        if m and atual and m.group(1) == "4":  # 4 = RUNNING (vale em qualquer idioma)
            nomes.add(atual)
    return sorted(nomes)


def nomes_docker(saida):
    return sorted({l for l in _linhas(saida) if RX_NOME_PASTA.fullmatch(l)})


def _escopo(host):
    h = host.strip("[]").split("%")[0]
    return "local" if (h.startswith("127.") or h == "::1") else "rede"


def _fechar_portas(achadas):
    return [f"{p}/{achadas[p]}" for p in sorted(achadas)]


def _juntar(achadas, porta, escopo):
    if achadas.get(porta) != "rede":  # se a mesma porta escuta na rede, vale "rede"
        achadas[porta] = escopo


def _separar_endereco(texto):
    """'host:porta' -> (host, porta) sem guardar o host; None se nao for uma porta."""
    host, _, porta = texto.rpartition(":")
    return (host, int(porta)) if porta.isdigit() and host else None


def portas_ss(saida):
    achadas = {}
    for l in _linhas(saida):
        c = l.split()
        if len(c) < 4 or c[0].upper() != "LISTEN":
            continue
        r = _separar_endereco(c[3])
        if r:
            _juntar(achadas, r[1], _escopo(r[0]))
    return _fechar_portas(achadas)


def portas_netstat(saida):
    """Linhas TCP em escuta (endereco remoto com porta 0, em qualquer idioma). Descarta endereco e PID."""
    achadas = {}
    for l in _linhas(saida):
        c = l.split()
        if len(c) < 3 or c[0].upper() != "TCP":
            continue
        local, remoto = _separar_endereco(c[1]), _separar_endereco(c[2])
        if local and remoto and remoto[1] == 0:
            _juntar(achadas, local[1], _escopo(local[0]))
    return _fechar_portas(achadas)


def contar_crontab(saida):
    return sum(1 for l in _linhas(saida) if not l.startswith("#"))


def contar_schtasks(saida):
    return len(_linhas(saida))


def dominio_sim_nao(saida):
    """True/False so se a saida for exatamente 'sim'/'nao'; qualquer outra coisa (inclusive um nome) vira None."""
    v = str(saida or "").strip().lower()
    return True if v == "sim" else False if v == "nao" else None


# ---------- coleta ----------

def _os_texto(sistema):
    if sistema == "Windows":
        try:
            v = sys.getwindowsversion()
            nome = "Windows 11" if (v.major, v.minor) == (10, 0) and v.build >= 22000 else \
                "Windows 10" if (v.major, v.minor) == (10, 0) else f"Windows {v.major}.{v.minor}"
            return f"{nome} (build {v.build})"
        except Exception:
            return "Windows"
    if sistema == "Linux":
        try:
            with open("/etc/os-release", encoding="utf-8", errors="replace") as f:
                m = re.search(r'^PRETTY_NAME="?([^"\n]+)"?', f.read(20000), re.M)
            if m:
                return m.group(1).strip()
        except OSError:
            pass
    try:
        u = os.uname()
        return f"{u.sysname} {u.release}"
    except (AttributeError, OSError):
        return str(sistema or "desconhecido")


def projetos_git(home):
    pasta = Path(home) / "dev"
    achados = []
    try:
        with os.scandir(pasta) as it:
            for e in it:
                if (e.is_dir(follow_symlinks=False) and RX_NOME_PASTA.fullmatch(e.name)
                        and (Path(e.path) / ".git").exists()):
                    achados.append(e.name)
    except OSError:
        pass
    return sorted(achados)


def projetos_com_situacao(home):
    pasta = Path(home) / "dev"
    achados = []
    try:
        with os.scandir(pasta) as it:
            for e in it:
                if (e.is_dir(follow_symlinks=False) and RX_NOME_PASTA.fullmatch(e.name)
                        and (Path(e.path) / "docs" / "situacao.md").is_file()):
                    achados.append(e.name)
    except OSError:
        pass
    return sorted(achados)


def coletar(sistema=None, executar=None, home=None, host=None, os_texto=None):
    sistema = sistema or sistema_atual()
    executar = executar or _executar
    home = Path(home) if home else Path(os.path.expanduser("~"))
    cmd = comandos(sistema)
    if host is None:
        try:
            host = socket.gethostname()
        except Exception:
            host = ""
    host = str(host or "").strip()
    if host and not parece_ip(host):
        host = host.split(".")[0]  # so o 1o rotulo: o resto seria o dominio
    d = {"sistema": sistema,
         "sistema_txt": os_texto if os_texto is not None else _os_texto(sistema),
         "host": "(oculto: é um IP)" if (not host or parece_ip(host)) else host}

    if sistema == "Windows":
        s = executar(cmd["servicos"])
        d["servicos"] = servicos_powershell(s) if s is not None else None
        if d["servicos"] is None:
            s = executar(cmd["servicos_alt"])
            d["servicos"] = servicos_sc(s) if s is not None else None
        p = executar(cmd["portas"])
        d["portas"] = portas_netstat(p) if p is not None else None
        a = executar(cmd["agendamentos"])
        d["agendamentos"] = contar_schtasks(a) if a is not None else None
        d["dominio"] = dominio_sim_nao(executar(cmd["dominio"]))
    else:
        s = executar(cmd["servicos"])
        d["servicos"] = servicos_systemd(s) if s is not None else None
        p = executar(cmd["portas"])
        d["portas"] = portas_ss(p) if p is not None else None
        a = executar(cmd["agendamentos"])
        d["agendamentos"] = contar_crontab(a) if a is not None else None
    c = executar(cmd["containers"])
    d["containers"] = nomes_docker(c) if c is not None else None
    d["projetos"] = projetos_git(home)
    return d


# ---------- texto ----------

def _lista(titulo, itens, motivo, limite=LIMITE_LISTA):
    if itens is None:
        return [f"- {titulo}: não coletado ({motivo})"]
    if not itens:
        return [f"- {titulo}: nenhum"]
    extra = f" (mostrando {limite} de {len(itens)})" if len(itens) > limite else ""
    return [f"- {titulo} ({len(itens)}){extra}: " + ", ".join(_item(i) for i in itens[:limite])]


def comando_remoto(apelido):
    """Comando que o DONO roda no terminal dele para a sessão remota aparecer com o apelido da máquina.
    Igual no Windows (PowerShell, cmd) e no Linux. O kit só mostra: nunca roda nem renomeia nada."""
    return f'claude remote-control --name "{apelido}"'


def montar_perfil(d, apelido, operador, aprovador, data, extra=""):
    linhas = [
        f"# Perfil da máquina (gerado por perfil.py em {data}; só leitura, sem endereços)",
        "",
        f"- Apelido: {apelido}",
        f"- Opera: {operador}",
        f"- Aprova: {aprovador}",
        f"- Nome nas sessões remotas (Windows e Linux; rode você no terminal, o kit não roda): {comando_remoto(apelido)}",
        f"- Sistema: {d['sistema_txt']}",
        f"- Nome na rede: {_item(d['host'])}",
        *([f"- Domínio do Windows: {'sim' if d['dominio'] else 'não'}"] if d.get("dominio") is not None else []),
        "",
        "## Serviços ativos",
        *_lista("Serviços", d["servicos"], MOTIVO["servicos"]),
        "",
        "## Portas que escutam (sem endereço: local = só esta máquina, rede = outras máquinas alcançam)",
        *_lista("Portas", d["portas"], MOTIVO["portas"]),
        "",
        "## Containers",
        *_lista("Containers", d["containers"], MOTIVO["containers"]),
        "",
        "## Projetos (pastas com .git em ~/dev)",
        *_lista("Projetos", d["projetos"], ""),
        "",
        "## Agendamentos (só a contagem)",
        (f"- Tarefas agendadas: {d['agendamentos']}" if d["agendamentos"] is not None
         else f"- Tarefas agendadas: não coletado ({MOTIVO['agendamentos']})"),
    ]
    texto = "\n".join(linhas) + "\n"
    if extra:
        texto += "\n" + extra.rstrip("\n") + "\n"
    return filtrar(texto)[0]


def montar_maquina(apelido, operador, aprovador):
    return (
        "# Esta máquina\n"
        f"- Máquina: {apelido}. Opera: {operador}. Aprova: {aprovador}.\n"
        f"- Só {aprovador} libera produção, deploy, senha, apagar, agendamento, parar serviço, firewall/SSH/DNS, "
        "dinheiro e o que for irreversível.\n"
        "- Detalhe da máquina (serviços, portas, apps, projetos): leia `~/.claude/local/perfil.md` só quando precisar.\n"
        "- Estado da máquina: ler `~/.claude/local/estado-maquina.md` (se existir) antes de explorar.\n"
    )


def secao(texto, titulo):
    """Linhas da secao '## <titulo>' (achada pelo titulo, em qualquer posicao) ate o proximo titulo."""
    linhas = str(texto).split("\n")
    achou, saida = False, []
    for l in linhas:
        if achou:
            if re.match(r"^#{1,2}\s", l):
                break
            saida.append(l.rstrip())
        elif re.match(rf"^##\s+{re.escape(titulo)}\s*$", l, re.I):
            achou = True
    while saida and not saida[0].strip():
        saida.pop(0)
    while saida and not saida[-1].strip():
        saida.pop()
    return saida


def _ler_curto(caminho, limite=300_000):
    try:
        with open(caminho, "rb") as f:
            return f.read(limite).decode("utf-8", errors="replace")
    except OSError:
        return ""


def resumo_extra(claude, home):
    claude = Path(claude)
    saida = []
    regras = secao(_ler_curto(claude / "CLAUDE.md"), "Regras desta máquina")
    if regras:
        texto, n = filtrar("\n".join(regras))
        saida += ["## Regras desta máquina (copiadas do CLAUDE.md; conferir)", texto]
        if n:
            saida.append(f"- ({n} linha(s) omitida(s) pelo filtro de segredo; veja o CLAUDE.md original)")
        saida.append("")
    titulos = []
    for l in _ler_curto(claude / "memory" / "MEMORY.md").split("\n"):
        for m in re.finditer(r"\[([^\]\n]{1,80})\]\(", l):
            titulos.append(m.group(1).strip())
    if titulos:
        saida += ["## Memória (só os títulos do índice)", *[f"- {_item(t)}" for t in titulos[:100]], ""]
    proj = projetos_com_situacao(home)
    if proj:
        saida += ["## Projetos com docs/situacao.md", "- " + ", ".join(_item(p) for p in proj), ""]
    return "\n".join(saida)


# ---------- gravacao ----------

def _diff(antigo, novo, nome):
    d = list(difflib.unified_diff(antigo.splitlines(), novo.splitlines(), f"{nome} (atual)", f"{nome} (proposto)",
                                  lineterm="", n=1))
    if len(d) > 60:
        d = d[:60] + ["... (diff cortado)"]
    return "\n".join(d)


def _pasta_ok(pasta):
    """A pasta existe como pasta de verdade (nao link) ou pode ser criada com modo 700."""
    pasta = Path(pasta)
    if pasta.is_symlink():
        raise OSError(f"{pasta.name}: é um link; não escrevo através de link")
    if not pasta.exists():
        pasta.mkdir(mode=0o700, parents=True)
    elif not pasta.is_dir():
        raise OSError(f"{pasta.name}: não é pasta")


def _gravar(caminho, texto):
    caminho = Path(caminho)
    _pasta_ok(caminho.parent)
    if caminho.is_symlink():
        raise OSError(f"{caminho.name}: é um link; não escrevo através de link")
    tmp = caminho.with_name(f".{caminho.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(texto)
        os.replace(tmp, caminho)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    try:
        os.chmod(caminho, 0o600)
    except OSError:
        pass


def claude_dir():
    cfg = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    return Path(os.path.expanduser(cfg)) if cfg else Path(os.path.expanduser("~")) / ".claude"


def planejar(claude, perfil_txt, maquina_txt, substituir, agora):
    """Lista de (rotulo, destino, texto, copia_antes|None, diff|None). Nao escreve nada."""
    claude = Path(claude)
    itens = []
    for rotulo, alvo, proposto, texto in (
            ("perfil", claude / "local" / "perfil.md", claude / "local" / "perfil-proposto.md", perfil_txt),
            ("maquina", claude / "rules" / "maquina.md", claude / "local" / "maquina-proposto.md", maquina_txt)):
        if alvo.exists() and not alvo.is_symlink():
            antigo = _ler_curto(alvo)
            df = _diff(antigo, texto, alvo.name) if antigo != texto else ""
            if substituir:
                itens.append((rotulo, alvo, texto, claude / "local" / f"{alvo.name}.bak-{agora}", df))
            else:
                itens.append((rotulo, proposto, texto, None, df))
        else:
            itens.append((rotulo, alvo, texto, None, None))
    return itens


def main(argv=None, executar=None, ler=input, tty=None, sistema=None, host=None, os_texto=None, hoje=None):
    ap = argparse.ArgumentParser(prog="perfil.py", description="Perfil local do ambiente (só leitura; grava só com ok).")
    ap.add_argument("--apelido")
    ap.add_argument("--operador")
    ap.add_argument("--aprovador")
    ap.add_argument("--resumo", action="store_true")
    ap.add_argument("--gravar", action="store_true", help="o ok do dono já foi dado: grava")
    ap.add_argument("--substituir", action="store_true")
    args = ap.parse_args(argv)
    tty = (sys.stdin.isatty() and sys.stdout.isatty()) if tty is None else tty
    claude = claude_dir()
    home = Path(os.path.expanduser("~"))

    d = coletar(sistema=sistema, executar=executar, home=home, host=host, os_texto=os_texto)

    campos = {}
    proposta_base = {"apelido": (limpar_nome(d["host"]) if not d["host"].startswith("(") else None) or "esta-maquina",
                     "operador": "o dono"}
    for chave, rotulo in (("apelido", "Apelido da máquina"), ("operador", "Quem opera"), ("aprovador", "Quem aprova")):
        padrao = proposta_base.get(chave) or campos.get("operador", "o dono")
        dado = getattr(args, chave)
        if dado is None and tty and not args.gravar:
            dado = ler(f"{rotulo} [{padrao}]: ").strip() or padrao
        elif dado is None:
            dado = padrao
        limpo = limpar_nome(dado)
        if limpo is None:
            print(f"{rotulo}: valor inválido (use só letras, números e pontuação simples, sem senha, token ou IP).")
            return 2
        campos[chave] = limpo

    data = hoje or datetime.now().strftime("%Y-%m-%d")
    extra = resumo_extra(claude, home) if args.resumo else ""
    perfil_txt = montar_perfil(d, campos["apelido"], campos["operador"], campos["aprovador"], data, extra)
    maquina_txt = montar_maquina(campos["apelido"], campos["operador"], campos["aprovador"])
    agora = datetime.now().strftime("%Y%m%d-%H%M%S")
    try:
        plano = planejar(claude, perfil_txt, maquina_txt, args.substituir, agora)
    except OSError as e:
        print(f"Parei: {e}")
        return 2

    print("=== Proposta (nada gravado ainda) ===")
    for rotulo, destino, texto, copia, df in plano:
        print(f"\n--- {destino} ---")
        print(texto.rstrip("\n"))
        if df:
            print(f"\nDiferença contra o arquivo atual:\n{df}")
        if destino.name.endswith("-proposto.md"):
            print(f"(o arquivo atual já existe e não será trocado; a proposta fica em {destino.name})")

    print(f"\nPara a sessão remota aparecer com o nome desta máquina (igual no Windows e no Linux), "
          f"rode você mesmo no terminal:\n  {comando_remoto(campos['apelido'])}\n"
          "O kit só mostra o comando: não roda nem renomeia nada.")

    if not args.gravar:
        if tty:
            resposta = ler("Gravar? [s/N]: ").strip().lower()
            gravar = resposta in ("s", "sim", "y", "yes")
        else:
            gravar = False
    else:
        gravar = True
    if not gravar:
        print("\nNada foi gravado. Para gravar depois do ok: perfil.py --gravar "
              "(com --apelido, --operador e --aprovador se quiser outros valores).")
        return 0

    try:
        # confere tudo antes de escrever qualquer coisa
        for _, destino, _, _, _ in plano:
            if destino.parent.is_symlink() or destino.is_symlink():
                raise OSError(f"{destino.name}: link no caminho; não escrevo")
        for _, destino, texto, copia, _ in plano:
            if copia is not None:
                _gravar(copia, _ler_curto(destino))
            _gravar(destino, texto)
            print(f"Gravado: {destino}")
    except OSError as e:
        print(f"Parei: {e}")
        return 2
    return 0


if __name__ == "__main__":
    for _f in (sys.stdin, sys.stdout):
        try:
            _f.reconfigure(encoding="utf-8")
        except Exception:
            pass
    sys.exit(main())
