#!/usr/bin/env python3
"""PreToolUse (Bash e Edit|Write|MultiEdit|NotebookEdit): o que mexe no sistema passa pelo dono.

Fecha o que o fiscal dos agentes provou em 25/12/2026 que os outros hooks deixavam passar sem pergunta.
PERGUNTA (o dono decide na tela):
- `sudo` fora da lista curta de leitura (ls, systemctl status, journalctl, nginx -t...). `deploy.sh` e serviço de staging passam.
- Serviço (systemctl/service restart, stop, start, enable, disable...; `reload` passa) e agendamento (`crontab` sem `-l`).
- Gravação em pasta do sistema (/etc, /opt, /srv, /boot, /root, /usr/local, cron e systemd), por comando, por `cd` ou por Edit/Write.
- Gravação no time e nas regras do Claude (`agents`, `skills`, `rules`, `commands`, `CLAUDE.md` da pasta do Claude).
- `rm -r` de uma pasta inteira de trabalho (a home, uma filha direta dela, um repositório inteiro), fora da pasta temporária.
- Instalação global (npm -g, pip --user, apt, `curl | bash`, `npx` de pacote que o projeto não tem) e lembra o changelog.
- Banco: `artisan migrate`, `db:*` e `tinker`, e SQL que grava por `mysql`, `mariadb` ou `psql`, quando o banco alvo não é de
  teste (nome terminado em _test, _testing, _dev, _staging ou listado em "bancos_de_teste" do config). Do `.env` só são lidas
  as chaves APP_ENV, DB_CONNECTION e DB_DATABASE.
- Script ou código embutido que chama `sudo` ou grava na produção ou no sistema (o que roda lá dentro não passa por hook).
- `git push` com commit de outro autor, quando o config tem "autor_git".
NEGA (e diz o caminho):
- Agente só leitura (qa, revisor-seg, investigador, fiscal) gravando pelo shell fora da pasta temporária e de ~/docs.
- `git commit` com assinatura de IA quando o config tem "commit_sem_ia": true, ou com autor diferente de "autor_git".
Leitura e o trabalho normal na pasta de desenvolvimento passam. É filtro do texto do comando: variável, crase e arquivo
chamado por outro arquivo escapam. Nunca trava a sessão: qualquer erro, sai calado."""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI.parent / "kit"))

SO_LEITURA = ("qa", "revisor-seg", "investigador", "fiscal")
RAIZES_SISTEMA = ("/etc", "/opt", "/srv", "/boot", "/root", "/usr/local", "/var/spool/cron", "/lib/systemd", "/usr/lib/systemd")
PASTAS_DO_CLAUDE = ("agents", "skills", "rules", "commands", "CLAUDE.md")
SUFIXOS_TESTE = ("_test", "_testing", "_dev", "_staging")
PREFIXOS = ("env", "time", "nohup", "nice", "ionice", "command", "exec", "setsid", "stdbuf", "timeout", "xargs")
OPCAO_COM_VALOR = ("-s", "-k", "-u", "-I", "-L", "-P", "-n", "-c", "-C", "-S")
MUTA_TODOS = ("rm", "rmdir", "mv", "tee", "truncate", "touch", "mkdir", "chmod", "chown", "chgrp", "unlink", "shred")
MUTA_DESTINO = ("cp", "install", "rsync", "ln", "scp")
GIT_MUTA = ("commit", "push", "merge", "rebase", "reset", "clean", "am", "apply", "cherry-pick", "revert", "rm", "mv",
            "restore", "add", "tag", "checkout", "switch", "stash", "pull")
GIT_LEITOR_PODE = ("checkout", "switch", "stash", "pull")  # o qa troca de branch para testar
INTERPRETES = ("python", "python3", "php", "node", "perl", "ruby", "bash", "sh", "zsh", "dash")
CLIENTES_SQL = ("mysql", "mariadb", "psql")

SUDO_LEITURA = {"true", "ls", "stat", "du", "df", "ss", "netstat", "lsof", "id", "whoami", "test", "head", "tail", "cat",
                "grep", "egrep", "zgrep", "zcat", "wc", "ps", "free", "uptime", "dmesg", "last", "getent", "readlink",
                "realpath", "file", "sha256sum", "md5sum", "journalctl", "which", "lsblk", "blkid", "mysqldump",
                "dpkg-query", "apt-cache"}
SUDO_LEITURA_SUB = {  # comando: primeiros argumentos que só leem
    "systemctl": {"status", "is-active", "is-enabled", "is-failed", "list-units", "list-unit-files", "list-timers",
                  "list-sockets", "list-dependencies", "show", "cat", "get-default"},
    "ufw": {"status"}, "nft": {"list"}, "crontab": {"-l"}, "certbot": {"certificates"}, "fail2ban-client": {"status"},
    "apt": {"list", "policy", "show", "search"}, "apt-get": {"changelog"}, "dpkg": {"-l", "-L", "-s", "-S", "--list", "--status"},
    "docker": {"ps", "logs", "inspect", "images", "version", "info", "top"},
    "podman": {"ps", "logs", "inspect", "images", "version", "info", "top"},
    "mysqladmin": {"status", "ping", "version", "processlist", "extended-status", "variables"},
}
SERVICO_MUDA = {"restart", "stop", "start", "enable", "disable", "mask", "unmask", "kill", "edit", "daemon-reload",
                "daemon-reexec", "set-default", "isolate", "reboot", "poweroff", "halt", "try-restart", "reload-or-restart"}
PACOTE_MUDA = {"install", "remove", "purge", "upgrade", "full-upgrade", "dist-upgrade", "autoremove", "reinstall"}

RX_SQL_GRAVA = re.compile(r"\b(update|insert|delete|replace|alter|drop|create|truncate|grant|revoke|rename|load\s+data|call)\b", re.I)
RX_CANO_SHELL = re.compile(r"\b(?:curl|wget)\b[^;&\n]*\|\s*(?:sudo\s+(?:-\S+\s+)*)?(?:(?:ba|z|da|k)?sh|python3?)\b")
RX_CANO_SQL = re.compile(r"\|\s*(?:sudo\s+(?:-\S+\s+)*)?(?:mysql|mariadb|psql)\b")
RX_CODIGO_GRAVA = re.compile(r"open\([^)]*,\s*['\"][wax+]|\.write|unlink|remove|rmtree|rename|file_put_contents|writeFile|"
                             r"appendFile|os\.system|subprocess|shutil|chmod|truncate|shell_exec|passthru|execSync")
RX_CAMINHO_NO_CODIGO = re.compile(r"['\"]((?:/|~/)[^'\"\s]+)['\"]")
RX_SUDO_NO_SHELL = re.compile(r"(?m)(?:^|[;&|(]|\bthen\b|\bdo\b|\$\()\s*sudo\s+\S")
RX_SUDO_NO_CODIGO = re.compile(r"\[\s*['\"]sudo['\"]\s*,|(?:system|popen|run|call|check_output|check_call|exec|shell_exec|"
                               r"passthru|execSync|spawn)\w*\(\s*f?['\"]sudo\s")
RX_IA = re.compile(r"Claude-Session:\s*https?://|Co-Authored-By:[^\n]*(?:Claude|Anthropic)|Generated with \[?Claude Code", re.I)
RX_EMAIL = re.compile(r"<([^<>\s]+@[^<>\s]+)>")
MAX_SCRIPT = 200_000


def _carregar(nome):
    spec = importlib.util.spec_from_file_location(nome.replace("-", "_"), AQUI / f"{nome}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gp = _carregar("guarda-producao")  # mesmo modo de dividir o comando, seguir o `cd` e achar redirecionamento


def config():
    try:
        from kit_projetos import config as ler
        return ler()
    except Exception:
        return {}


def resolver(caminho, base):
    """Caminho absoluto e resolvido; None se depende de variável ou crase. Curinga: vale a pasta antes dele."""
    if not caminho or re.search(r"[$`]", caminho):
        return None
    m = re.search(r"[*?\[{]", caminho)
    if m:
        antes = caminho[:m.start()]
        caminho = antes if antes.endswith("/") else os.path.dirname(antes)
        if not caminho:
            caminho = "."
    try:
        return Path(os.path.normpath(os.path.join(base, os.path.expanduser(caminho)))).resolve()
    except (OSError, RuntimeError, ValueError):
        return None


def dentro(p, raiz):
    try:
        p.relative_to(raiz)
        return True
    except ValueError:
        return False


def em_alguma(p, raizes):
    return any(dentro(p, r) for r in raizes)


def raizes_sistema():
    return [Path(r) for r in RAIZES_SISTEMA]


def pastas_do_claude():
    bases = {Path.home() / ".claude"}
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        bases.add(Path(os.environ["CLAUDE_CONFIG_DIR"]).expanduser())
    achadas = set()
    for b in bases:
        for nome in PASTAS_DO_CLAUDE:
            try:
                achadas.add((b / nome).resolve())
            except (OSError, RuntimeError):
                pass
    return achadas


def areas_temporarias(dados):
    """Pastas onde gravar é livre. KIT_TMP_LIVRE (pastas separadas por os.pathsep) troca a lista padrão de temporárias."""
    troca = os.environ.get("KIT_TMP_LIVRE")
    padrao = [Path(tempfile.gettempdir()), Path("/tmp"), Path("/var/tmp")]
    areas = [Path(x) for x in troca.split(os.pathsep) if x] if troca else padrao
    areas += [Path("/dev"), Path.home() / ".claude" / "state"]
    if isinstance(dados.get("scratchpad_dir"), str) and dados["scratchpad_dir"]:
        areas.append(Path(dados["scratchpad_dir"]))
    saida = []
    for a in areas:
        try:
            saida.append(a.resolve())
        except (OSError, RuntimeError):
            pass
    return saida


def comando(toks):
    """(tem sudo, opções do sudo, verbo, argumentos) do trecho, sem prefixos (env, time, timeout...) nem VAR=valor."""
    i, sudo, opcoes = 0, False, []
    while i < len(toks):
        t = toks[i]
        nome = t.rsplit("/", 1)[-1]
        if re.fullmatch(r"[A-Za-z_]\w*=.*", t):
            i += 1
        elif nome == "sudo":
            sudo, i = True, i + 1
            while i < len(toks) and toks[i].startswith("-"):
                op, i = toks[i], i + 1
                opcoes.append(op)
                if op == "--":
                    break
                if re.fullmatch(r"-[A-Za-z]*[ugpCDhrtTU]", op) and i < len(toks):
                    i += 1
        elif nome in PREFIXOS:
            i += 1
            while i < len(toks) and (toks[i].startswith("-") or re.fullmatch(r"\d+(?:\.\d+)?[smhd]?", toks[i])):
                i += 2 if toks[i] in OPCAO_COM_VALOR else 1
        else:
            return sudo, opcoes, nome, toks[i + 1:]
    return sudo, opcoes, "", []


def posicionais(args):
    return [a for a in args if not a.startswith("-")]


def codigo_embutido(verbo, args):
    """O texto de `python -c`, `php -r`, `node -e`... (None se o comando não é isso)."""
    if verbo.rstrip("0123456789.") not in ("python", "php", "node", "perl", "ruby"):
        return None
    for i, a in enumerate(args[:-1]):
        if a in ("-c", "-r", "-e", "--eval", "-p"):
            return args[i + 1]
    return None


def escritas(cmd, cwd, nivel=0):
    """[(verbo, caminho resolvido ou None, recursivo)] de cada gravação explícita; segue `cd`, `sh -c` e `eval`."""
    achadas, base = [], cwd
    for trecho in gp._trechos(cmd):
        for alvo in gp.redirecoes(trecho):
            achadas.append((">", resolver(alvo, base), False))
        toks = gp.tokens(trecho)
        interno = gp._texto_de_dentro(toks)
        if interno is not None and interno.strip() != cmd.strip() and nivel < 3:
            achadas += escritas(interno, base, nivel + 1)
        _, _, verbo, args = comando(toks)
        pos, opc = posicionais(args), [a for a in args if a.startswith("-")]
        if verbo in MUTA_TODOS:
            rec = verbo == "rm" and any(re.fullmatch(r"-[A-Za-z]*[rR][A-Za-z]*|--recursive", o) for o in opc)
            alvos = pos[1:] if verbo in ("chmod", "chown", "chgrp") else pos
            achadas += [(verbo, resolver(a, base), rec) for a in alvos] or [(verbo, None, rec)]
        elif verbo in MUTA_DESTINO:
            achadas.append((verbo, resolver(pos[-1], base) if pos else None, False))
        elif verbo in ("sed", "perl") and any(re.fullmatch(r"-[A-Za-z]*i.*|--in-place.*", o) for o in opc):
            achadas += [(verbo + " -i", resolver(a, base), False) for a in pos[1:]] or [(verbo + " -i", None, False)]
        elif verbo == "dd":
            achadas += [("dd", resolver(a[3:], base), False) for a in args if a.startswith("of=")]
        elif verbo == "find" and any(a in ("-delete", "-exec", "-execdir") for a in args):
            if "-delete" in args or any(a in MUTA_TODOS for a in args):
                achadas.append(("find", resolver(pos[0], base) if pos else None, False))
        elif verbo == "git":
            pasta, resto = base, list(args)
            while resto and resto[0] in ("-C", "-c") and len(resto) > 1:
                if resto[0] == "-C":
                    pasta = str(resolver(resto[1], base) or base)
                resto = resto[2:]
            if resto and resto[0] in GIT_MUTA:
                achadas.append(("git " + resto[0], resolver(".", pasta), False))
        codigo = codigo_embutido(verbo, args)
        if codigo and RX_CODIGO_GRAVA.search(codigo):
            achadas += [(verbo + " embutido", resolver(c, base), False) for c in RX_CAMINHO_NO_CODIGO.findall(codigo)]
        base = gp._novo_cwd(toks, base)
    return achadas


def so_staging(unidades):
    return bool(unidades) and all("staging" in u.lower() and not u.lower().startswith("nginx") for u in unidades)


def servico_livre(verbo, args):
    """systemctl/service que não muda serviço compartilhado: leitura, `reload` e unidade só de staging."""
    pos = posicionais(args)
    if verbo == "systemctl":
        sub, unidades = (pos[0] if pos else ""), pos[1:]
    else:  # service <nome> <ação>
        sub, unidades = (pos[1] if len(pos) > 1 else "status"), pos[:1]
    if sub not in SERVICO_MUDA:
        return True
    return sub in ("restart", "stop", "start", "try-restart") and so_staging(unidades)


def sql_do_cliente(verbo, args, trecho, cmd):
    """(grava?, banco) de um mysql/mariadb/psql. Grava: SQL de escrita em -e/-c, arquivo na entrada ou cano."""
    textos, banco, i = [], "", 0
    com_valor = ("-u", "-h", "-P", "-S", "-U", "-p", "-f", "-o") if verbo == "psql" else ("-u", "-h", "-P", "-S")
    while i < len(args):
        a = args[i]
        if a in ("-e", "--execute", "-c", "--command") and i + 1 < len(args):
            textos.append(args[i + 1])
            i += 2
        elif a.startswith(("--execute=", "--command=")):
            textos.append(a.split("=", 1)[1])
            i += 1
        elif a in ("-D", "-d", "--database", "--dbname") and i + 1 < len(args):
            banco, i = args[i + 1], i + 2
        elif a.startswith(("--database=", "--dbname=")):
            banco, i = a.split("=", 1)[1], i + 1
        elif a in com_valor:
            i += 2
        elif a.startswith("-"):
            i += 1
        else:
            banco, i = banco or a, i + 1
    entrada = bool(re.search(r"(?<![<\d])<(?!<)\s*\S", gp._sem_maior_entre_aspas(trecho).replace("'", " ").replace('"', " ")
                             if not textos else "")) or bool(RX_CANO_SQL.search(cmd)) and not textos
    return entrada or any(RX_SQL_GRAVA.search(t) for t in textos), banco


def banco_de_teste(nome, conf):
    lista = conf.get("bancos_de_teste")
    extras = [x for x in lista if isinstance(x, str)] if isinstance(lista, list) else []
    return bool(nome) and (nome.lower().endswith(SUFIXOS_TESTE) or nome in extras)


def banco_do_artisan(pasta, args):
    """(conexão, banco, ambiente) do .env que o artisan vai usar. Só essas três chaves são lidas."""
    amb = next((a.split("=", 1)[1] for a in args if a.startswith("--env=")), "")
    achado = {}
    try:
        with open(os.path.join(pasta, ".env" + (f".{amb}" if amb else "")), encoding="utf-8", errors="replace") as f:
            for linha in f.read(MAX_SCRIPT).splitlines():
                m = re.match(r"\s*(APP_ENV|DB_CONNECTION|DB_DATABASE)\s*=\s*['\"]?([^'\"#\s]*)", linha)
                if m:
                    achado[m.group(1)] = m.group(2)
    except OSError:
        return None
    return achado.get("DB_CONNECTION", ""), achado.get("DB_DATABASE", ""), achado.get("APP_ENV", "")


def motivo_artisan(verbo, args, base, conf):
    toks = [verbo] + list(args)
    i = next((k for k, t in enumerate(toks) if t.rsplit("/", 1)[-1] == "artisan"), None)
    if i is None or i + 1 >= len(toks):
        return None
    sub = toks[i + 1]
    if not (sub == "tinker" or sub == "migrate" or sub.startswith(("migrate:", "db:"))) \
            or sub in ("migrate:status", "db:show", "db:table", "db:monitor"):
        return None
    pasta = os.path.dirname(str(resolver(toks[i], base) or os.path.join(base, "artisan")))
    alvo = banco_do_artisan(pasta, toks[i + 2:])
    if alvo is None:
        return f"`artisan {sub}` sem `.env` que eu consiga conferir: não sei em que banco ele grava"
    conexao, banco, amb = alvo
    producao = amb.lower() in ("production", "prod")
    if not producao and (banco_de_teste(banco, conf) or banco == ":memory:"
                         or (conexao == "sqlite" and amb.lower() in ("local", "testing", "dev", "development", "staging"))):
        return None
    return f"`artisan {sub}` grava no banco `{banco or 'não identificado'}` (ambiente `{amb or 'não dito'}`), que não é de teste"


def sudo_so_le(opcoes, verbo, args):
    if not verbo:  # sudo -l, -v, -k: só consulta; sudo -i, -s, -e: abre shell ou editor
        return bool(opcoes) and not any(re.fullmatch(r"-[A-Za-z]*[ise][A-Za-z]*", o) for o in opcoes)
    if verbo == "deploy.sh":
        return True
    pos = posicionais(args)
    if verbo == "find":
        return not any(a in ("-delete", "-exec", "-execdir", "-ok", "-fprint") for a in args)
    if verbo in SUDO_LEITURA:
        return True
    if verbo in ("systemctl", "service"):
        return servico_livre(verbo, args)
    if verbo == "nginx":
        return bool(args) and all(a in ("-t", "-T", "-v", "-V", "-q", "-c") or not a.startswith("-") for a in args) \
            and any(a in ("-t", "-T", "-v", "-V") for a in args)
    if verbo in ("iptables", "ip6tables"):
        return bool(args) and all(re.fullmatch(r"-[LSnv]+|--line-numbers|--list|-t", a) or not a.startswith("-") for a in args)
    if verbo in SUDO_LEITURA_SUB:
        primeiro = args[0] if args else ""
        return primeiro in SUDO_LEITURA_SUB[verbo] or (bool(pos) and pos[0] in SUDO_LEITURA_SUB[verbo])
    return False


def chama_sudo(verbo, args, base):
    """O arquivo de script chamado (ou o código embutido) roda `sudo` lá dentro?"""
    codigo = codigo_embutido(verbo, args)
    if codigo is not None:
        return bool(RX_SUDO_NO_CODIGO.search(codigo))
    nome = verbo.rstrip("0123456789.")
    if nome in INTERPRETES:
        alvo = next((a for a in args if not a.startswith("-")), "")
        if args and args[0] in ("-m", "-c"):
            return False
    elif verbo.endswith((".sh", ".py", ".php")):
        return False  # chamado pelo nome solto: sem a pasta não dá para achar o arquivo
    else:
        return False
    p = resolver(alvo, base)
    if p is None or p.name == "deploy.sh":
        return False
    try:
        if not p.is_file() or p.stat().st_size > MAX_SCRIPT:
            return False
        texto = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    shell = nome in ("bash", "sh", "zsh", "dash") or p.suffix == ".sh"
    return bool((RX_SUDO_NO_SHELL if shell else RX_SUDO_NO_CODIGO).search(texto))


def tem_local(pacote, base):
    p = Path(base)
    for pasta in [p, *list(p.parents)[:5]]:
        if (pasta / "node_modules" / ".bin" / pacote).exists():
            return True
    return False


def motivo_instalacao(verbo, args, base):
    pos = posicionais(args)
    primeiro = pos[0] if pos else ""
    if verbo in ("npm", "pnpm") and primeiro in ("install", "i", "add", "uninstall", "remove", "rm", "update", "link") \
            and any(a in ("-g", "--global", "--location=global") for a in args):
        return f"`{verbo} {primeiro} -g` instala para a máquina toda"
    if (verbo == "yarn" and pos[:2] == ["global", "add"]) or (verbo == "composer" and primeiro == "global"):
        return f"`{verbo} global` instala para a máquina toda"
    pip = verbo.startswith("pip") or (verbo.startswith("python") and args[:2] == ["-m", "pip"])
    if pip and "install" in pos and any(a in ("--user", "--break-system-packages") for a in args):
        return "`pip install` fora de ambiente virtual instala para o usuário ou para o sistema"
    if (verbo in ("pipx", "gem", "cargo") and primeiro == "install") or (verbo == "uv" and pos[:2] == ["tool", "install"]):
        return f"`{verbo} install` instala fora do projeto"
    if verbo in ("apt", "apt-get", "aptitude", "snap") and primeiro in PACOTE_MUDA or (verbo == "dpkg" and "-i" in args):
        return f"`{verbo} {primeiro or '-i'}` muda os pacotes do sistema"
    if verbo in ("npx", "bunx", "uvx") or (verbo in ("pnpm", "yarn") and primeiro == "dlx"):
        pacote = pos[1] if primeiro == "dlx" and len(pos) > 1 else primeiro
        if pacote and not any(a in ("--no-install", "--no") for a in args) and not tem_local(pacote.split("@")[0] or pacote, base):
            return f"`{verbo} {pacote}` baixa e roda um pacote que o projeto não tem instalado"
    return None


def git_saida(pasta, *args):
    try:
        r = subprocess.run(["git", "--no-optional-locks", "-C", pasta, *args], capture_output=True, text=True, timeout=2)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def motivo_git(args, base, cmd, conf):
    """(decisão, motivo) para commit e push, conforme "commit_sem_ia" e "autor_git" do config."""
    pasta, resto = base, list(args)
    while resto and resto[0] in ("-C", "-c") and len(resto) > 1:
        if resto[0] == "-C":
            pasta = str(resolver(resto[1], base) or base)
        resto = resto[2:]
    sub = resto[0] if resto else ""
    esperado = RX_EMAIL.search(conf.get("autor_git") or "") if isinstance(conf.get("autor_git"), str) else None
    if sub == "commit":
        if conf.get("commit_sem_ia") is True and RX_IA.search(cmd):
            return "deny", "a mensagem do commit tem assinatura de IA e o dono não quer essa linha. Tire a linha e repita o commit."
        if esperado:
            dito = re.search(r"--author=[^\n]*?<([^<>\s]+)>|GIT_AUTHOR_EMAIL=['\"]?([^\s'\"]+)|user\.email=['\"]?([^\s'\"]+)", cmd)
            email = next((g for g in dito.groups() if g), "") if dito else git_saida(pasta, "config", "user.email").strip()
            if email and email.lower() != esperado.group(1).lower():
                autor = conf["autor_git"]
                nome = autor.split("<")[0].strip()
                return "deny", (f"o commit sairia com outro autor. O combinado é `{autor}`: repita com "
                                f"`git -c user.name=\"{nome}\" -c user.email={esperado.group(1)} commit ...`.")
    if sub == "push" and esperado:
        emails = [e for e in git_saida(pasta, "log", "HEAD", "--not", "--remotes", "--format=%ae%n%ce", "-n", "500").split() if e]
        fora = [e for e in emails if e.lower() != esperado.group(1).lower()]
        if fora:
            return "ask", (f"{len(fora)} registro(s) de autor ou de quem gravou, em commits que vão subir, não são `{conf['autor_git']}`. "
                           "Depois do envio só dá para corrigir forçando")
    return None, None


def avaliar_bash(cmd, cwd, dados, conf, nivel=0):
    """(negação ou None, lista de motivos de pergunta)."""
    perguntas, base = [], cwd
    if RX_CANO_SHELL.search(cmd):
        perguntas.append("baixa um script da internet e roda direto (`curl | sh`)")
    for trecho in gp._trechos(cmd):
        toks = gp.tokens(trecho)
        interno = gp._texto_de_dentro(toks)
        if interno is not None and interno.strip() != cmd.strip() and nivel < 3:
            nega, mais = avaliar_bash(interno, base, dados, conf, nivel + 1)
            if nega:
                return nega, []
            perguntas += mais
        sudo, opcoes, verbo, args = comando(toks)
        sql = sql_do_cliente(verbo, args, trecho, cmd) if verbo in CLIENTES_SQL else None
        if sql and sql[0] and not banco_de_teste(sql[1], conf):
            perguntas.append(f"SQL que grava no banco `{sql[1] or 'não identificado'}`, que não é de teste")
        elif sudo and not sql and not sudo_so_le(opcoes, verbo, args):
            perguntas.append(f"`sudo {verbo or ' '.join(opcoes)}` não está na lista de leitura: como administrador, nada mais confere o comando")
        elif not sudo and verbo in ("systemctl", "service") and not servico_livre(verbo, args):
            perguntas.append(f"`{verbo} {' '.join(posicionais(args)[:2])}` muda um serviço da máquina")
        if verbo == "crontab" and "-l" not in args:
            perguntas.append("`crontab` sem `-l` troca os agendamentos (faça backup antes)")
        instala = motivo_instalacao(verbo, args, base)
        if instala:
            perguntas.append(instala + ". Registre no changelog de infra: o quê, versão, por quê e como tirar")
        banco = motivo_artisan(verbo, args, base, conf)
        if banco:
            perguntas.append(banco)
        if not sudo and chama_sudo(verbo, args, base):
            perguntas.append("o script chama `sudo`: o que ele faz como administrador não passa pelas guardas")
        if verbo == "git":
            decisao, motivo = motivo_git(args, base, cmd, conf)
            if decisao == "deny":
                return motivo, []
            if decisao == "ask":
                perguntas.append(motivo)
        base = gp._novo_cwd(toks, base)
    return None, perguntas


def motivo_de_caminho(p, verbo, recursivo, livres, prod):
    if em_alguma(p, raizes_sistema()):
        return f"`{verbo}` grava em pasta do sistema ({p})"
    if em_alguma(p, pastas_do_claude()):
        return f"`{verbo}` muda o time ou as regras do Claude ({p})"
    if prod and gp.em_producao(str(p), prod, None, gp.nomes_de_staging()):  # inclusive depois de `cd` relativo
        return f"`{verbo}` grava na produção ({p})"
    if recursivo and not em_alguma(p, livres):
        casa = Path.home().resolve()
        if p == casa or p.parent == casa or len(p.parts) <= 3 or (p / ".git").exists():
            return f"`rm -r` apaga uma pasta inteira de trabalho ({p})"
    return None


def decidir(dados):
    """("deny" | "ask" | None, motivo)."""
    nome, ti = dados.get("tool_name"), dados.get("tool_input") or {}
    cwd = os.path.abspath(os.path.expanduser(dados.get("cwd") or os.getcwd()))
    livres = areas_temporarias(dados)
    if nome in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        p = resolver(ti.get("file_path") or ti.get("notebook_path") or "", cwd)
        motivo = motivo_de_caminho(p, nome, False, livres, None) if p else None
        return ("ask", motivo) if motivo else (None, "")
    if nome != "Bash" or not isinstance(ti.get("command"), str) or not ti["command"].strip():
        return None, ""
    cmd, conf = ti["command"], config()
    achadas = escritas(cmd, cwd)
    agente = dados.get("agent_type")
    if agente in SO_LEITURA:
        relatorios = livres + [(Path.home() / "docs").resolve()]  # o relatório do qa e do revisor-seg vai em ~/docs
        for verbo, p, _ in achadas:
            if verbo.startswith("git ") and verbo[4:] in GIT_LEITOR_PODE:
                continue
            if p is not None and not em_alguma(p, relatorios):
                return "deny", (f"o agente `{agente}` é só leitura e este comando grava (`{verbo}` em {p}). Devolva ao gerente "
                                "o que precisa mudar; arquivo de apoio, só na pasta temporária.")
    nega, perguntas = avaliar_bash(cmd, cwd, dados, conf)
    if nega:
        return "deny", nega
    prod = gp.pasta_prod()
    for verbo, p, rec in achadas:
        motivo = motivo_de_caminho(p, verbo, rec, livres, prod) if p else None
        if motivo:
            perguntas.append(motivo)
    unicas = list(dict.fromkeys(perguntas))
    return ("ask", "; ".join(unicas[:3])) if unicas else (None, "")


def main():
    try:
        dados = json.load(sys.stdin)
    except Exception:
        return
    if not isinstance(dados, dict):
        return
    decisao, motivo = decidir(dados)
    if decisao:
        fim = "" if decisao == "deny" else ". Com o ok do dono, pode seguir."
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decisao,
                                                 "permissionDecisionReason": "guarda-sistema: " + motivo + fim}},
                         ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
