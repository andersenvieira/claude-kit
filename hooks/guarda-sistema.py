#!/usr/bin/env python3
"""PreToolUse (Bash e Edit|Write|MultiEdit|NotebookEdit): o que mexe no sistema passa pelo dono.

Fecha o que o fiscal dos agentes provou em 25/12/2026 que os outros hooks deixavam passar sem pergunta. Regra geral: lista do
que só LÊ; o resto, com `sudo` ou sobre pasta do sistema, pergunta. O comando é lido por um analisador de shell (aspas, `;`,
`&&`, `|`, `( )`, `$( )`, crase, `<( )`, redirecionamento, heredoc e `sh -c`), com a pasta atual seguida por `cd`.
PERGUNTA (o dono decide na tela):
- `sudo` fora da lista de leitura. journalctl, dmesg, ss e blkid só com opção que lê; find só com teste e `-exec` de leitura;
  crontab só `-l`. `deploy.sh` e serviço de staging passam.
- Serviço (systemctl/service restart, stop, start, enable, disable...; `reload` passa) e agendamento (`crontab` sem `-l`,
  `at`, `batch`, `atrm`, `systemd-run --on-*`).
- Gravação em pasta do sistema (/etc, /opt, /srv, /boot, /root, /usr/local, cron e systemd), por comando, por `cd`, por
  Edit/Write, por download (curl -o, wget -P, tar -C, unzip -d, patch), `cp -t`, `find -fprint`; e comando fora da lista
  de leitura rodando lá (`cd /etc && make install`).
- Gravação na pasta do Claude (~/.claude, ~/.claude-*, CLAUDE_CONFIG_DIR: settings, hooks, agents, skills, a pasta
  inteira), em ~/.claude.json e no config do kit. Passa o que o Claude Code grava no uso (state, projects, logs, memory...).
- `rm -r` de uma pasta inteira de trabalho (a home, uma filha direta dela, um repositório inteiro), fora da pasta temporária.
- Instalação global (npm/pnpm/bun -g, pip --user, apt, `curl | bash`, baixar e rodar, `npx` de pacote que o projeto não tem).
- Banco: SQL por `mysql`, `mariadb` ou `psql` (com ou sem sudo) só passa se só lê (SELECT, SHOW, SET da sessão...) ou se grava
  em banco de teste (nome terminado em _test, _testing, _dev, _staging ou em "bancos_de_teste" do config); usuário, senha,
  FLUSH, KILL, `\\!`, INTO OUTFILE e banco.tabela de outro banco perguntam. `artisan migrate`, `db:*` e `tinker` leem o banco
  como o Laravel: variável da linha ou `export`, `.env.<APP_ENV>`, `.env` da pasta do artisan (só APP_ENV, DB_CONNECTION
  e DB_DATABASE).
- Script ou código embutido (python -c, heredoc, `sh -c`) que chama `sudo` ou grava na produção ou no sistema.
- `git push` com commit de outro autor, quando o config tem "autor_git".
NEGA (e diz o caminho):
- Agente só leitura (qa, revisor-seg, investigador, fiscal) gravando, pelo shell ou por Edit/Write, fora da pasta temporária
  e de ~/docs. Do git ele só troca de branch sem descartar nada, faz pull e vê o stash (list/show).
- `git commit` com assinatura de IA quando o config tem "commit_sem_ia": true, ou com autor diferente de "autor_git".
Leitura e o trabalho normal na pasta de desenvolvimento passam. É filtro do texto do comando: variável e arquivo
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
# Dentro da pasta do Claude (~/.claude, ~/.claude-*, CLAUDE_CONFIG_DIR) tudo é do time e das regras (settings, hooks, agents,
# skills, rules, kit...), menos o que o próprio Claude Code e o kit gravam no uso normal:
LIVRES_DO_CLAUDE = {"state", "projects", "todos", "shell-snapshots", "statsig", "logs", "debug", "cache", "plans", "session-env",
                    "file-history", "paste-cache", "ide", "telemetry", "history.jsonl", "memory"}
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

# Lista do que só lê. Com `sudo`, ou sobre pasta do sistema, o que não está aqui pergunta ao dono.
SUDO_LEITURA = {"true", "ls", "stat", "du", "df", "netstat", "lsof", "id", "whoami", "test", "head", "tail", "cat",
                "grep", "egrep", "zgrep", "zcat", "wc", "ps", "free", "uptime", "last", "getent", "readlink",
                "realpath", "file", "sha256sum", "md5sum", "which", "lsblk", "mysqldump", "dpkg-query"}
LEITORES = SUDO_LEITURA | {"less", "more", "fgrep", "rg", "ag", "zless", "bzcat", "xzcat", "diff", "cmp", "comm", "sha1sum",
                           "sha512sum", "b2sum", "cksum", "basename", "dirname", "tree", "[", "echo", "printf", "jq", "namei",
                           "getfacl", "lsattr", "whereis", "type", "false", "date", "pwd", "column", "cut", "nl", "od", "xxd",
                           "hexdump", "strings", "tr", "cd", "pushd", "popd", "source", ".", "sleep",
                           # palavras do shell que não gravam (o redirecionamento delas é conferido à parte)
                           ":", "for", "case", "in", "esac", "select", "local", "declare", "typeset", "export", "readonly",
                           "read", "set", "shift", "return", "exit", "break", "continue", "wait", "trap", "unset", "let",
                           "[[", "]]"}
# Comando: (opções curtas que só leem, curtas que levam valor, longas que só leem). Opção fora daqui: não é leitura.
LEITURA_POR_OPCAO = {
    "journalctl": ("abefhklmqrxN", "cDFgMnopStTuU", {
        "--all", "--boot", "--list-boots", "--catalog", "--cursor", "--after-cursor", "--show-cursor", "--directory", "--file",
        "--dmesg", "--disk-usage", "--field", "--fields", "--follow", "--grep", "--case-sensitive", "--help", "--header",
        "--identifier", "--exclude-identifier", "--lines", "--merge", "--machine", "--no-full", "--full", "--no-hostname",
        "--no-pager", "--no-tail", "--output", "--output-fields", "--pager-end", "--priority", "--facility", "--quiet",
        "--reverse", "--since", "--until", "--system", "--user", "--unit", "--user-unit", "--utc", "--verify", "--version",
        "--list-catalog", "--dump-catalog", "--invocation", "--list-invocations", "--list-namespaces", "--namespace"}),
    "dmesg": ("deHhJkPrSTtuWwx", "FfLls", {
        "--color", "--decode", "--file", "--facility", "--human", "--json", "--kernel", "--level", "--nopager", "--raw",
        "--syslog", "--notime", "--show-delta", "--since", "--until", "--time-format", "--userspace", "--follow",
        "--follow-new", "--ctime", "--reltime", "--buffer-size", "--force-prefix", "--help", "--version"}),
    "ss": ("aAbDeEfFHilmMnNoOprRsStTuwx0346", "", {
        "--all", "--listening", "--numeric", "--resolve", "--processes", "--tcp", "--udp", "--unix", "--info", "--memory",
        "--extended", "--options", "--summary", "--no-header", "--oneline", "--ipv4", "--ipv6", "--family", "--query",
        "--raw", "--packet", "--threads", "--help", "--version", "--context", "--contexts", "--events", "--bpf", "--vsock",
        "--tipc", "--xdp", "--cgroup", "--inet-sockopt", "--tos", "--dccp", "--sctp", "--mptcp"}),
    "blkid": ("ploLsUtnkdiuSO", "", {"--probe", "--output", "--list-one", "--label", "--uuid", "--match-tag", "--help"}),
}
FIND_SEM_VALOR = {"-print", "-print0", "-ls", "-prune", "-quit", "-true", "-false", "-not", "-a", "-and", "-o", "-or",
                  "-empty", "-readable", "-writable", "-executable", "-nouser", "-nogroup", "-depth", "-mount", "-xdev",
                  "-follow", "-daystart", "-noleaf", "-ignore_readdir_race", "-noignore_readdir_race", "-H", "-L", "-P",
                  "-d", "-help", "--help", "-version"}
FIND_COM_VALOR = {"-name", "-iname", "-path", "-ipath", "-wholename", "-iwholename", "-regex", "-iregex", "-regextype", "-type",
                  "-xtype", "-size", "-mtime", "-mmin", "-atime", "-amin", "-ctime", "-cmin", "-newer", "-anewer", "-cnewer",
                  "-user", "-group", "-uid", "-gid", "-perm", "-links", "-inum", "-samefile", "-lname", "-ilname",
                  "-maxdepth", "-mindepth", "-fstype", "-used", "-context", "-printf", "-D", "-files0-from"}
SUDO_LEITURA_SUB = {  # comando: primeiros argumentos que só leem
    "systemctl": {"status", "is-active", "is-enabled", "is-failed", "list-units", "list-unit-files", "list-timers",
                  "list-sockets", "list-dependencies", "show", "cat", "get-default"},
    "ufw": {"status"}, "nft": {"list"}, "certbot": {"certificates"}, "fail2ban-client": {"status"},
    "apt": {"list", "policy", "show", "search"}, "apt-cache": {"policy", "show", "search", "showpkg", "depends", "rdepends",
                                                                 "madison", "pkgnames", "stats"},
    "apt-get": {"changelog"}, "dpkg": {"-l", "-L", "-s", "-S", "--list", "--status"},
    "docker": {"ps", "logs", "inspect", "images", "version", "info", "top"},
    "podman": {"ps", "logs", "inspect", "images", "version", "info", "top"},
    "mysqladmin": {"status", "ping", "version", "processlist", "extended-status", "variables"},
}
SERVICO_MUDA = {"restart", "stop", "start", "enable", "disable", "mask", "unmask", "kill", "edit", "daemon-reload",
                "daemon-reexec", "set-default", "isolate", "reboot", "poweroff", "halt", "try-restart", "reload-or-restart"}
PACOTE_MUDA = {"install", "remove", "purge", "upgrade", "full-upgrade", "dist-upgrade", "autoremove", "reinstall"}

RX_CANO_SHELL = re.compile(r"\b(?:curl|wget)\b[^;&\n]*\|\s*(?:sudo\s+(?:-\S+\s+)*)?(?:(?:ba|z|da|k)?sh|python3?)\b")
RX_CODIGO_GRAVA = re.compile(r"open\([^)]*,\s*['\"][wax+]|\.write|unlink|remove|rmtree|rename|file_put_contents|writeFile|"
                             r"appendFile|os\.system|subprocess|shutil|chmod|truncate|shell_exec|passthru|execSync")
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
    """Caminho absoluto e resolvido; None se depende de variável ou crase, ou se é relativo e a pasta atual não se sabe
    (base None, depois de `cd $VAR`). Curinga: vale a pasta antes dele. $HOME e ${HOME} no começo valem como ~."""
    if caminho:
        caminho = re.sub(r"^\$(\{HOME\}|HOME)(?=/|$)", "~", caminho)
    if not caminho or re.search(r"[$`]", caminho):
        return None
    if base is None and not caminho.startswith(("/", "~")):
        return None
    m = re.search(r"[*?\[{]", caminho)
    if m:
        antes = caminho[:m.start()]
        caminho = antes if antes.endswith("/") else os.path.dirname(antes)
        if not caminho:
            caminho = "."
    try:
        return Path(os.path.normpath(os.path.join(base or "/", os.path.expanduser(caminho)))).resolve()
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


def bases_do_claude():
    casa = Path.home()
    bases = {casa / ".claude"}
    try:
        bases |= {p for p in casa.glob(".claude*") if p.is_dir()}  # ~/.claude-conta2 e afins
    except OSError:
        pass
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        bases.add(Path(os.environ["CLAUDE_CONFIG_DIR"]).expanduser())
    achadas = set()
    for b in bases:
        try:
            achadas.add(b.resolve())
        except (OSError, RuntimeError):
            pass
    return achadas


def arquivos_de_regra():
    """Fora da pasta do Claude, o que também decide o que as guardas deixam passar: ~/.claude.json e o config do kit."""
    casa, saida = Path.home(), []
    for p in (casa / ".claude.json", casa / ".config" / "kit", os.environ.get("KIT_CONFIG")):
        try:
            if p:
                saida.append(Path(p).expanduser().resolve())
        except (OSError, RuntimeError):
            pass
    return saida


def no_claude(p):
    """O caminho é do time ou das regras do Claude (a pasta inteira, settings, hooks, agents...) ou do config do kit?"""
    for b in bases_do_claude():
        if p == b:
            return True
        if dentro(p, b) and p.relative_to(b).parts[0] not in LIVRES_DO_CLAUDE:
            return True
    return em_alguma(p, arquivos_de_regra())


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


RESERVADAS = {"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "!", "{", "}", "time"}
RX_REDIR_OP = re.compile(r"(\d*)(&>>|&>|>>|>\||>&|<<<|<<-|<<|<>|<&|>|<)")
SEPARA_PALAVRA = set(" \t\n;&|()<>")


def _fim_crase(s, i):
    """Posição logo depois da crase que fecha a aberta antes de i."""
    while i < len(s):
        if s[i] == "\\":
            i += 2
            continue
        if s[i] == "`":
            return i + 1
        i += 1
    return len(s)


def _fim_aspas(s, i):
    """Posição logo depois da aspa dupla que fecha a aberta antes de i ($(...) e crase lá dentro contam inteiros)."""
    while i < len(s):
        c = s[i]
        if c == "\\":
            i += 2
        elif c == '"':
            return i + 1
        elif s.startswith("$(", i):
            i = _balanceado(s, i + 2)
        elif c == "`":
            i = _fim_crase(s, i + 1)
        else:
            i += 1
    return len(s)


def _balanceado(s, i):
    """Posição logo depois do `)` que fecha o `(` aberto antes de i, respeitando aspas, crase e parênteses dentro."""
    prof = 1
    while i < len(s):
        c = s[i]
        if c == "\\":
            i += 2
            continue
        if c == "'":
            j = s.find("'", i + 1)
            i = len(s) if j < 0 else j + 1
            continue
        if c == '"':
            i = _fim_aspas(s, i + 1)
            continue
        if c == "`":
            i = _fim_crase(s, i + 1)
            continue
        if c == "(":
            prof += 1
        elif c == ")":
            prof -= 1
            if prof == 0:
                return i + 1
        i += 1
    return len(s)


def _palavra(s, i):
    """(valor sem aspas, posição final, comandos de dentro de $(...) e crase). `$` fica no valor: caminho com ele não resolve."""
    buf, dentro_cmd, n = [], [], len(s)
    while i < n:
        c = s[i]
        if c in SEPARA_PALAVRA:
            if c == "(" and buf and buf[-1].endswith("="):  # vetor: x=(a b)
                j = _balanceado(s, i + 1)
                buf.append("$" + s[i:j])
                i = j
                continue
            break
        if c == "\\":
            if i + 1 < n and s[i + 1] != "\n":
                buf.append(s[i + 1])
            i += 2
        elif c == "'":
            j = s.find("'", i + 1)
            j = n if j < 0 else j
            buf.append(s[i + 1:j])
            i = j + 1
        elif s.startswith("$'", i):
            j = i + 2
            while j < n and s[j] != "'":
                j += 2 if s[j] == "\\" else 1
            buf.append(s[i + 2:j].encode("utf-8", "replace").decode("unicode_escape", "replace"))
            i = j + 1
        elif c == '"':
            i += 1
            while i < n and s[i] != '"':
                d = s[i]
                if d == "\\" and i + 1 < n and s[i + 1] in '$`"\\\n':
                    if s[i + 1] != "\n":
                        buf.append(s[i + 1])
                    i += 2
                elif s.startswith("$(", i):
                    j = _balanceado(s, i + 2)
                    dentro_cmd.append(s[i + 2:j - 1])
                    buf.append(s[i:j])
                    i = j
                elif d == "`":
                    j = _fim_crase(s, i + 1)
                    dentro_cmd.append(s[i + 1:j - 1])
                    buf.append("$" + s[i:j])
                    i = j
                else:
                    buf.append(d)
                    i += 1
            i += 1
        elif s.startswith("$(", i):
            j = _balanceado(s, i + 2)
            dentro_cmd.append(s[i + 2:j - 1])
            buf.append(s[i:j])
            i = j
        elif c == "`":
            j = _fim_crase(s, i + 1)
            dentro_cmd.append(s[i + 1:j - 1])
            buf.append("$" + s[i:j])
            i = j
        else:
            buf.append(c)
            i += 1
    return "".join(buf), i, dentro_cmd


def _novo_simples(cano=False):
    return {"palavras": [], "redirs": [], "heredoc": None, "dentro": [], "cano": cano}


def lexar(cmd):
    """Lê o comando como o bash: aspas, escape, separadores, redirecionamento (>, >>, >|, &>, N>), heredoc, subshell `( )`,
    $(...), crase e <(...). Devolve a lista de comandos simples (dicionários) e marcas "(" e ")" de subshell."""
    itens, atual, pendentes, i, n = [], _novo_simples(), [], 0, len(cmd)

    def fechar(cano=False):
        nonlocal atual
        if atual["palavras"] or atual["redirs"] or atual["dentro"]:
            itens.append(atual)
        atual = _novo_simples(cano)

    while i < n:
        c = cmd[i]
        if c in " \t":
            i += 1
        elif c == "\\" and cmd.startswith("\\\n", i):
            i += 2
        elif c == "\n":
            fechar()
            i += 1
            for simples, delim, tira_tab in pendentes:  # o corpo do heredoc começa na linha seguinte
                corpo = []
                while i < n:
                    j = cmd.find("\n", i)
                    j = n if j < 0 else j
                    linha, i = cmd[i:j], j + 1
                    if (linha.lstrip("\t") if tira_tab else linha) == delim:
                        break
                    corpo.append(linha)
                simples["heredoc"] = "\n".join(corpo)
            pendentes = []
        elif c == "#":
            j = cmd.find("\n", i)
            i = n if j < 0 else j
        elif cmd.startswith(("&&", "||", ";;"), i):
            fechar()
            i += 2
        elif cmd.startswith("|&", i) or c == "|":
            fechar(cano=True)
            i += 2 if cmd.startswith("|&", i) else 1
        elif c == ";" or (c == "&" and not cmd.startswith("&>", i)):
            fechar()
            i += 1
        elif c == "(":
            fechar()
            itens.append("(")
            i += 1
        elif c == ")":
            fechar()
            itens.append(")")
            i += 1
        elif cmd.startswith(("<(", ">("), i):
            j = _balanceado(cmd, i + 2)
            atual["dentro"].append(cmd[i + 2:j - 1])
            atual["palavras"].append("$" + cmd[i:j])
            i = j
        else:
            m = RX_REDIR_OP.match(cmd, i)
            if m:
                op, i = m.group(2), m.end()
                while i < n and cmd[i] in " \t":
                    i += 1
                alvo, i, dentro = _palavra(cmd, i)
                atual["dentro"] += dentro
                if op in ("<<", "<<-"):
                    pendentes.append((atual, alvo, op == "<<-"))
                elif op == "<<<":
                    atual["heredoc"] = alvo
                else:
                    atual["redirs"].append((op, alvo))
            else:
                palavra, i, dentro = _palavra(cmd, i)
                atual["dentro"] += dentro
                if palavra or not dentro:
                    atual["palavras"].append(palavra)
    fechar()
    return itens


def palavras_do_comando(simples):
    """As palavras sem as reservadas do início (if, then, while, !, {...)."""
    p = list(simples["palavras"])
    while p and p[0] in RESERVADAS:
        p.pop(0)
    return p


def novo_cwd(toks, base):
    """Pasta depois de um `cd`/`pushd`. Destino que depende de variável, crase ou `-`: a pasta passa a ser desconhecida (None)."""
    if not toks or toks[0] not in ("cd", "pushd"):
        return base
    alvo = next((a for a in toks[1:] if not a.startswith("-")), "~")
    if alvo == "-":
        return None
    p = resolver(alvo, base)
    return str(p) if p is not None else None


def codigo_do_comando(verbo, args, simples):
    """O código que o intérprete roda: `-c`/`-e`/`-r` ou o heredoc quando o script vem da entrada (`python3 -`, `php` sem arquivo)."""
    codigo = codigo_embutido(verbo, args)
    if codigo is not None:
        return codigo
    if verbo.rstrip("0123456789.") in ("python", "php", "node", "perl", "ruby") and simples["heredoc"] is not None:
        pos = [a for a in args if not a.startswith("-") or a == "-"]
        if not pos or pos[0] == "-":
            return simples["heredoc"]
    return None


def escritas_do_comando(verbo, args, base):
    """[(verbo, caminho resolvido ou None, recursivo)] de cada gravação explícita do comando (sem redirecionamento)."""
    achadas = []
    pos, opc = posicionais(args), [a for a in args if a.startswith("-")]
    alvo_t = valor_de_opcao(args, ("-t", "--target-directory"))  # cp/mv/install/ln -t PASTA
    if verbo in MUTA_TODOS:
        rec = verbo == "rm" and any(re.fullmatch(r"-[A-Za-z]*[rR][A-Za-z]*|--recursive", o) for o in opc)
        alvos = pos[1:] if verbo in ("chmod", "chown", "chgrp") else pos
        if verbo == "mv" and alvo_t:
            alvos = alvos + [alvo_t]
        achadas += [(verbo, resolver(a, base), rec) for a in alvos] or [(verbo, None, rec)]
    elif verbo in MUTA_DESTINO:
        destino = alvo_t if alvo_t and verbo in ("cp", "install", "ln") else (pos[-1] if pos else None)
        achadas.append((verbo, resolver(destino, base) if destino else None, False))
    elif verbo in ("curl", "wget", "tar", "unzip", "patch", "mysqldump"):
        achadas += [(verbo, resolver(a, base), False) for a in saidas_de_download_e_pacote(verbo, args)]
    elif verbo in ("sed", "perl") and any(re.fullmatch(r"-[A-Za-z]*i.*|--in-place.*", o) for o in opc):
        achadas += [(verbo + " -i", resolver(a, base), False) for a in pos[1:]] or [(verbo + " -i", None, False)]
    elif verbo == "dd":
        achadas += [("dd", resolver(a[3:], base), False) for a in args if a.startswith("of=")]
    elif verbo == "find":
        if "-delete" in args or any(a in MUTA_TODOS for a in args):
            achadas.append(("find", resolver(pos[0], base) if pos else None, False))
        achadas += [("find " + a, resolver(args[k + 1], base), False) for k, a in enumerate(args[:-1])
                    if a in ("-fprint", "-fprint0", "-fprintf", "-fls")]
    elif verbo == "git":
        pasta, resto = base, list(args)
        while resto and resto[0] in ("-C", "-c") and len(resto) > 1:
            if resto[0] == "-C":
                pasta = str(resolver(resto[1], base) or base)
            resto = resto[2:]
        if resto and resto[0] in GIT_MUTA:
            nome = "git " + resto[0] if git_so_troca_de_branch(resto, pasta) else "git " + " ".join(resto[:3]) + " (grava)"
            achadas.append((nome, resolver(".", pasta), False))
    return achadas


GIT_DESCARTA = {"-f", "--force", "-p", "--patch", "--ours", "--theirs", "--discard-changes", "-B", "-C", "-m", "--merge",
                "--overwrite-ignore", "--pathspec-from-file", "-t", "--track", "--orphan"}


def git_so_troca_de_branch(resto, pasta):
    """O que o agente só leitura pode do git: trocar de branch (sem descartar nada), puxar, listar ou ver o stash."""
    sub, args = resto[0], resto[1:]
    if sub == "pull":
        return True
    if sub == "stash":
        return bool(args) and args[0] in ("list", "show")
    if sub not in ("checkout", "switch"):
        return False
    if any(a == "--" or a.split("=", 1)[0] in GIT_DESCARTA or re.fullmatch(r"-[a-zA-Z]*[fpBCm][a-zA-Z]*", a) for a in args):
        return False
    pos = [a for a in args if not a.startswith("-")]
    if len(pos) > 1:
        return False  # `checkout branch arquivo` traz o arquivo de outra branch por cima do atual
    return not any(a in (".", "*") or os.path.exists(os.path.join(pasta or "/", a)) for a in pos)


def valor_de_opcao(args, nomes):
    """O valor de `-x VALOR`, `-xVALOR` (opção curta no fim do grupo, como `-sLo arq`) ou `--nome=VALOR`."""
    curtas = [n[1] for n in nomes if re.fullmatch(r"-\w", n)]
    longas = [n for n in nomes if n.startswith("--")]
    for k, a in enumerate(args):
        if a == "--":
            break
        if any(a.startswith(n + "=") for n in longas):
            return a.split("=", 1)[1]
        if a in longas and k + 1 < len(args):
            return args[k + 1]
        if re.fullmatch(r"-[A-Za-z]+", a) and a[-1] in curtas and k + 1 < len(args):
            return args[k + 1]
        m = re.fullmatch(r"-([A-Za-z]*?)([%s])(.+)" % "".join(curtas), a) if curtas and not a.startswith("--") else None
        if m:
            return m.group(3)
    return None


def saidas_de_download_e_pacote(verbo, args):
    """Onde curl, wget, tar, unzip, patch e mysqldump gravam ("." quando gravam na pasta atual). Saída padrão ("-") não conta."""
    saidas = []
    if verbo == "curl":
        saidas += [valor_de_opcao(args, ("-o", "--output")), valor_de_opcao(args, ("--output-dir",)),
                   valor_de_opcao(args, ("-D", "--dump-header")), valor_de_opcao(args, ("-c", "--cookie-jar"))]
        if any(a in ("-O", "--remote-name", "--remote-name-all") or re.fullmatch(r"-[A-Za-z]*O[A-Za-z]*", a) for a in args):
            saidas.append(".")
    elif verbo == "wget":
        doc = valor_de_opcao(args, ("-O", "--output-document"))
        pasta = valor_de_opcao(args, ("-P", "--directory-prefix"))
        saidas += [doc, pasta, valor_de_opcao(args, ("-o", "--output-file", "-a", "--append-output"))]
        if not doc and not pasta and "--spider" not in args:
            saidas.append(".")
    elif verbo == "tar":
        modo = next((a for a in args if not a.startswith("--")), "")
        extrai = any(a in ("--extract", "--get") for a in args) or (bool(re.fullmatch(r"-?[A-Za-z]+", modo)) and "x" in modo)
        cria = any(a in ("--create", "--append", "--update") for a in args) or (bool(re.fullmatch(r"-?[A-Za-z]+", modo))
                                                                                  and bool(set("cru") & set(modo)))
        if extrai:
            saidas.append(valor_de_opcao(args, ("-C", "--directory")) or ".")
        elif cria:
            saidas.append(valor_de_opcao(args, ("-f", "--file")))
    elif verbo == "unzip" and not any(re.fullmatch(r"-[A-Za-z]*[lptvZ][A-Za-z]*", a) for a in args):
        saidas.append(valor_de_opcao(args, ("-d",)) or ".")
    elif verbo == "patch" and "--dry-run" not in args:
        saidas.append(valor_de_opcao(args, ("-d", "--directory")) or ".")
        saidas.append(valor_de_opcao(args, ("-o", "--output")))
    elif verbo == "mysqldump":
        saidas.append(valor_de_opcao(args, ("-r", "--result-file")))
    return [x for x in saidas if x and x != "-"]


RX_LITERAL = re.compile(r"""['"]([^'"\s]+)['"]""")


def caminho_no_codigo(texto):
    """Texto entre aspas que parece caminho: absoluto, ~/, ./, ../, com barra ou nome com extensão."""
    return bool(re.match(r"[/~.]", texto) or "/" in texto or re.fullmatch(r"[\w.-]+\.[A-Za-z]\w{0,5}", texto)) \
        and "://" not in texto


def escritas_do_codigo(verbo, codigo, base):
    if not codigo or not RX_CODIGO_GRAVA.search(codigo):
        return []
    return [(verbo + " embutido", resolver(c, base), False) for c in RX_LITERAL.findall(codigo) if caminho_no_codigo(c)]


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


SQL_LEITURA = {"select", "show", "desc", "describe", "explain", "values", "table", "help", "begin", "commit", "rollback",
               "savepoint", "release", "unlock", "pragma", "with", "checksum", "check"}
SQL_GRAVA_BANCO = {"insert", "update", "delete", "replace", "truncate", "create", "alter", "drop", "rename", "load", "merge",
                   "optimize", "repair", "analyze", "vacuum", "reindex", "cluster", "comment"}
SQL_OBJETO_DO_SERVIDOR = {"user", "role", "server", "tablespace", "extension", "plugin", "logfile", "resource", "publication",
                          "subscription", "language"}
PSQL_META_LEITURA = re.compile(r"d\S*|l\+?|list|x|timing|conninfo|q|quit|\?|pset|echo|encoding|set|h|z|sf|sv|errverbose")
RX_SQL_ESCRITA = re.compile(r"\b(insert|update|delete|merge|truncate|drop|alter|create)\b", re.I)
RX_SQL_PERIGO = re.compile(r"\binto\s+(?:outfile|dumpfile)\b|\bsoname\b|\b(?:pg_terminate_backend|pg_cancel_backend|"
                           r"pg_reload_conf|pg_rotate_logfile|pg_promote|lo_export|lo_import|pg_file_write|pg_write_file|"
                           r"set_config|dblink_exec|pg_read_file|pg_read_binary_file|pg_ls_dir|sys_exec|sys_eval|load_file)\s*\(",
                           re.I)
RX_SQL_QUALIFICADO = re.compile(r"\b(?:from|into|update|table|join|exists|truncate)\s+(?:only\s+)?[`\"]?(\w+)[`\"]?\s*\.\s*[`\"]?\w",
                                re.I)


def _sql_sem_texto(t):
    """O SQL sem texto entre aspas e sem comentário (o `/*! ... */` do MySQL roda: fica)."""
    saida, i, n = [], 0, len(t)
    while i < n:
        c = t[i]
        if c in "'\"":
            j = i + 1
            while j < n and not (t[j] == c and t[j + 1:j + 2] != c):
                j += 2 if t[j] in ("\\", c) else 1
            saida.append(" '' ")
            i = j + 1
        elif t.startswith("--", i) or c == "#":
            j = t.find("\n", i)
            i = n if j < 0 else j
        elif t.startswith("/*!", i):
            i += 3
            while i < n and t[i].isdigit():
                i += 1
        elif t.startswith("/*", i):
            j = t.find("*/", i + 2)
            i = n if j < 0 else j + 2
        elif t.startswith("*/", i):
            i += 2
        else:
            saida.append(c)
            i += 1
    return "".join(saida)


def motivo_do_texto_sql(texto, banco, conf, verbo):
    """Motivo para perguntar, ou None se todo comando do texto só lê ou só grava em banco de teste."""
    if re.search(r"\$\(|`|\$\{|\$[A-Za-z_]", texto):
        return "SQL montado por variável ou por outro comando: não dá para ler antes de rodar"
    atual = banco
    for st in re.split(r";|\n(?=\s*\\)", _sql_sem_texto(texto)):
        st = st.strip()
        if not st:
            continue
        if st.startswith("\\"):
            meta, *resto = st[1:].split() or [""]
            if meta in ("c", "connect") and resto:
                atual = resto[0]
            elif not PSQL_META_LEITURA.fullmatch(meta):
                return f"`\\{meta}` no cliente do banco roda arquivo, grava arquivo ou abre o shell"
            continue
        palavras = st.lower().split()
        kw = palavras[0]
        if RX_SQL_PERIGO.search(st):
            return "SQL que lê ou grava arquivo, carrega plugin ou mexe em processo do servidor"
        if kw == "use" and len(palavras) > 1:
            atual = palavras[1].strip("`\"")
            continue
        if kw in SQL_LEITURA and not (kw in ("with", "explain") and RX_SQL_ESCRITA.search(st)):
            continue
        if kw == "start" and palavras[1:2] == ["transaction"]:
            continue
        if kw == "set" and not re.search(r"\b(?:global|persist|persist_only|password)\b|@@global", st, re.I) \
                and not re.match(r"set\s+(?:default\s+)?role\b", st, re.I):
            continue  # variável da sessão (SET NAMES, SET @x, SET sql_mode)
        if kw in SQL_GRAVA_BANCO or kw in ("with", "explain"):
            alvos = [atual]
            m = re.match(r"(?:create|alter|drop)\s+(?:or\s+replace\s+)?(?:(?:temporary|unique|fulltext|spatial|online|"
                         r"ignore|definer\s*=\s*\S+)\s+)*(\w+)(?:\s+if(?:\s+not)?\s+exists)?\s+[`\"]?(\w+)?", st, re.I)
            if m and m.group(1).lower() in SQL_OBJETO_DO_SERVIDOR:
                return f"`{kw.upper()} {m.group(1).upper()}` muda o servidor do banco"
            if m and m.group(1).lower() in ("database", "schema"):
                alvos = [m.group(2) or ""]
            if verbo != "psql":  # no MySQL, banco.tabela grava em outro banco
                alvos += RX_SQL_QUALIFICADO.findall(st)
            fora = [a for a in alvos if not banco_de_teste(a, conf)]
            if fora:
                return f"SQL que grava no banco `{fora[0] or 'não identificado'}`, que não é de teste"
            continue
        return f"`{kw.upper()}` não está na lista de leitura do banco: muda o servidor, a senha, um processo ou roda arquivo"
    return None


def motivo_sql(verbo, args, simples, conf):
    """Motivo para perguntar de um mysql/mariadb/psql (-e/-c, heredoc, arquivo na entrada ou cano), ou None."""
    textos, banco, i = [], "", 0
    com_valor = ("-u", "-h", "-P", "-S", "-U", "-p", "-o") if verbo == "psql" else ("-u", "-h", "-P", "-S")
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
        elif a in ("-f", "--file") and verbo == "psql" and i + 1 < len(args):
            textos.append("\\i " + args[i + 1])
            i += 2
        elif a in com_valor:
            i += 2
        elif a.startswith("-"):
            i += 1
        else:
            banco, i = banco or a, i + 1
    if simples["heredoc"] is not None and not textos:
        textos.append(simples["heredoc"])
    if not textos:
        if (simples["cano"] or any(op == "<" for op, _ in simples["redirs"])) and not banco_de_teste(banco, conf):
            return f"SQL de arquivo ou de outro comando vai para o banco `{banco or 'não identificado'}`, que não é de teste"
        return None
    return next((m for m in (motivo_do_texto_sql(t, banco, conf, verbo) for t in textos) if m), None)


def motivo_agenda(verbo, args):
    if verbo == "crontab" and not crontab_so_le(args):
        return "`crontab` sem `-l` troca os agendamentos (faça backup antes)"
    if verbo in ("at", "batch") and not (verbo == "at" and args and args[0] in ("-l", "-c", "-V")):
        return f"`{verbo}` agenda um comando para depois (agendamento fora do crontab)"
    if verbo == "atrm":
        return "`atrm` apaga um agendamento"
    if verbo == "systemd-run" and any(a.startswith(("--on-", "--timer-property")) for a in args):
        return "`systemd-run --on-...` cria um agendamento (timer do systemd)"
    return None


def banco_de_teste(nome, conf):
    lista = conf.get("bancos_de_teste")
    extras = [x for x in lista if isinstance(x, str)] if isinstance(lista, list) else []
    return bool(nome) and (nome.lower().endswith(SUFIXOS_TESTE) or nome in extras)


CHAVES_DO_BANCO = ("APP_ENV", "DB_CONNECTION", "DB_DATABASE")


def banco_do_artisan(pasta, args, ambiente):
    """(conexão, banco, ambiente) que o artisan vai usar. Como o Laravel: `--env=x` ou APP_ENV da linha escolhem `.env.x`
    (se existir) e variável da linha ou do `export` vale mais que o arquivo. Do arquivo só essas três chaves são lidas."""
    flag = next((a.split("=", 1)[1] for a in args if a.startswith("--env=")), "")
    amb = flag or ambiente.get("APP_ENV", "")
    achado, lido = {}, False
    for nome in ([f".env.{amb}"] if amb else []) + [".env"]:
        try:
            with open(os.path.join(pasta, nome), encoding="utf-8", errors="replace") as f:
                for linha in f.read(MAX_SCRIPT).splitlines():
                    m = re.match(r"\s*(APP_ENV|DB_CONNECTION|DB_DATABASE)\s*=\s*['\"]?([^'\"#\s]*)", linha)
                    if m:
                        achado[m.group(1)] = m.group(2)
            lido = True
            break
        except OSError:
            continue
    if not lido and not any(k in ambiente for k in CHAVES_DO_BANCO):
        return None
    achado.update({k: ("" if "$" in v else v) for k, v in ambiente.items() if k in CHAVES_DO_BANCO})
    if flag:
        achado["APP_ENV"] = flag
    return achado.get("DB_CONNECTION", ""), achado.get("DB_DATABASE", ""), achado.get("APP_ENV", "")


def atribuicoes(toks):
    """VAR=valor da frente do comando (inclusive depois de `env`)."""
    saida = {}
    for t in toks:
        m = re.fullmatch(r"([A-Za-z_]\w*)=(.*)", t)
        if m:
            saida[m.group(1)] = m.group(2)
        elif t.rsplit("/", 1)[-1] not in PREFIXOS and not t.startswith("-") and t != "sudo":
            break
    return saida


def motivo_artisan(toks, base, conf, ambiente):
    """Pergunta se `artisan migrate`, `db:*` ou `tinker` vai gravar num banco que não é de teste. Vale `php artisan`,
    `./artisan`, `../outro/artisan` e `php -d x=y ../outro/artisan`: o `.env` lido é o da pasta do arquivo artisan."""
    i = next((k for k, t in enumerate(toks) if t.rsplit("/", 1)[-1] == "artisan"), None)
    if i is None or i + 1 >= len(toks):
        return None
    sub = toks[i + 1]
    if not (sub == "tinker" or sub == "migrate" or sub.startswith(("migrate:", "db:"))) \
            or sub in ("migrate:status", "db:show", "db:table", "db:monitor"):
        return None
    arquivo = resolver(toks[i], base)
    amb_total = {**ambiente, **atribuicoes(toks)}
    alvo = banco_do_artisan(os.path.dirname(str(arquivo)), toks[i + 2:], amb_total) if arquivo else None
    if alvo is None:
        return f"`artisan {sub}` sem `.env` que eu consiga conferir: não sei em que banco ele grava"
    conexao, banco, amb = alvo
    producao = amb.lower() in ("production", "prod")
    if not producao and (banco_de_teste(banco, conf) or banco == ":memory:"
                         or (conexao == "sqlite" and amb.lower() in ("local", "testing", "dev", "development", "staging"))):
        return None
    return f"`artisan {sub}` grava no banco `{banco or 'não identificado'}` (ambiente `{amb or 'não dito'}`), que não é de teste"


def opcoes_de_leitura(args, curtas, com_valor, longas):
    """Toda opção está na lista do que só lê? `-fu nginx`, `-n50` e `--since=x` valem."""
    for a in args:
        if a == "--":
            break
        if a.startswith("--"):
            if a.split("=", 1)[0] not in longas:
                return False
        elif a.startswith("-") and len(a) > 1 and not re.fullmatch(r"-\d+", a):
            for c in a[1:]:
                if c in com_valor:
                    break  # o resto do grupo é o valor
                if c not in curtas:
                    return False
    return True


def find_so_le(args):
    """`find` só com teste e saída na tela; `-exec`/`-ok` só com comando de leitura. -delete, -fprint, -fls...: não."""
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-exec", "-execdir", "-ok", "-okdir"):
            j = i + 1
            while j < len(args) and args[j] not in (";", "+"):
                j += 1
            sudo, _, verbo, resto = comando(args[i + 1:j])
            if sudo or not verbo or verbo == "deploy.sh" or not sudo_so_le([], verbo, resto):
                return False
            i = j + 1
        elif a in FIND_COM_VALOR or re.fullmatch(r"-newer[aBcmt][aBcmt]", a):
            i += 2
        elif a in FIND_SEM_VALOR or a in ("!", "(", ")", ",") or not a.startswith("-") or re.fullmatch(r"-O\d", a):
            i += 1
        else:
            return False
    return True


def crontab_so_le(args):
    """`crontab -l` (com ou sem `-u usuário`) e nada mais."""
    i, viu_l = 0, False
    while i < len(args):
        a = args[i]
        if a == "-u":
            i += 2
            continue
        if a != "-l":
            return False
        viu_l, i = True, i + 1
    return viu_l


def e_leitura(verbo, args):
    """O comando só lê (lista do que só lê, conferindo as opções quando o mesmo programa também grava)."""
    if verbo == "deploy.sh" or not verbo:
        return False
    if verbo in LEITORES:
        return True
    if verbo == "sed":
        return not any(re.fullmatch(r"-[A-Za-z]*i.*|--in-place.*", a) for a in args)
    if verbo in ("awk", "gawk", "mawk"):
        programa = next((a for a in args if not a.startswith("-")), "")
        return not any(a.startswith(("-i", "--inplace")) for a in args) and not re.search(r"[>|]|system", programa)
    return sudo_so_le([], verbo, args)


def sudo_so_le(opcoes, verbo, args):
    if not verbo:  # sudo -l, -v, -k: só consulta; sudo -i, -s, -e: abre shell ou editor
        return bool(opcoes) and not any(re.fullmatch(r"-[A-Za-z]*[ise][A-Za-z]*", o) for o in opcoes)
    if verbo == "deploy.sh":
        return True
    pos = posicionais(args)
    if verbo == "find":
        return find_so_le(args)
    if verbo in SUDO_LEITURA:
        return True
    if verbo in LEITURA_POR_OPCAO:
        return opcoes_de_leitura(args, *LEITURA_POR_OPCAO[verbo])
    if verbo == "crontab":
        return crontab_so_le(args)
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
    if base is None:
        return False
    p = Path(base)
    for pasta in [p, *list(p.parents)[:5]]:
        if (pasta / "node_modules" / ".bin" / pacote).exists():
            return True
    return False


def motivo_instalacao(verbo, args, base):
    pos = posicionais(args)
    primeiro = pos[0] if pos else ""
    if verbo in ("npm", "pnpm", "bun") and primeiro in ("install", "i", "add", "uninstall", "remove", "rm", "update", "link") \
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
    pasta = pasta or os.getcwd()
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


TRATADOS = set(MUTA_TODOS) | set(MUTA_DESTINO) | set(CLIENTES_SQL) | {
    "dd", "git", "curl", "wget", "tar", "unzip", "patch", "mysqldump", "crontab", "at", "batch", "atrm", "systemd-run",
    "systemctl", "service", "sed", ""}  # destino de gravação já conferido caso a caso


def pasta_do_sistema_tocada(args, base):
    """A pasta do sistema em que o comando roda (pasta atual) ou que ele recebe como argumento; None se nenhuma."""
    sistema = raizes_sistema()
    if base is not None and em_alguma(Path(base), sistema):
        return base
    for a in args:
        valor = a.split("=", 1)[1] if a.startswith("--") and "=" in a else a
        if valor.startswith("-") or "://" in valor:
            continue
        p = resolver(valor, base)
        if p is not None and em_alguma(p, sistema):
            return p
    return None


def verbos_de(texto):
    """Os verbos dos comandos de um texto (para saber o que roda dentro de $(...) e <(...))."""
    saida = []
    for item in lexar(texto):
        if isinstance(item, dict):
            saida.append(comando(palavras_do_comando(item))[2])
    return saida


class Analise:
    """Uma passada pelo comando: gravações achadas, perguntas e negação (git commit)."""

    def __init__(self, conf):
        self.conf, self.achadas, self.perguntas, self.nega, self.texto = conf, [], [], None, ""
        self.ambiente = {}  # export VAR=valor (e VAR=valor sozinho) valem para os comandos seguintes

    def rodar(self, cmd, base, nivel=0):
        if nivel > 4 or self.nega:
            return
        if nivel == 0:
            self.texto = cmd  # o commit olha o texto todo (export GIT_AUTHOR_EMAIL=... && git commit)
        if RX_CANO_SHELL.search(cmd):
            self.perguntas.append("baixa um script da internet e roda direto (`curl | sh`)")
        pilha, baixados = [], set()
        for item in lexar(cmd):
            if item == "(":
                pilha.append(base)
                continue
            if item == ")":
                base = pilha.pop() if pilha else base
                continue
            base = self.simples(item, base, nivel, baixados)
            if self.nega:
                return

    def simples(self, s, base, nivel, baixados):
        for dentro in s["dentro"]:
            self.rodar(dentro, base, nivel + 1)
        for op, alvo in s["redirs"]:
            if op in (">", ">>", ">|", "&>", "&>>", "<>") or (op == ">&" and not re.fullmatch(r"\d+-?|-", alvo)):
                if alvo != "/dev/null":
                    self.achadas.append((">", resolver(alvo, base), False))
        toks = palavras_do_comando(s)
        if not toks:
            return base
        interno = gp._texto_de_dentro(toks)
        if interno is not None:
            self.rodar(interno, base, nivel + 1)
        sudo, opcoes, verbo, args = comando(toks)
        nome = verbo.rstrip("0123456789.")
        if nome in gp.SHELLS and s["heredoc"] is not None and interno is None \
                and not [a for a in args if not a.startswith("-")]:
            self.rodar(s["heredoc"], base, nivel + 1)  # bash <<EOT ... EOT: o corpo é o script
        self.achadas += escritas_do_comando(verbo, args, base)
        codigo = codigo_do_comando(verbo, args, s)
        self.achadas += escritas_do_codigo(verbo, codigo, base)
        self.perguntas_do_comando(s, sudo, opcoes, verbo, args, base, baixados)
        if verbo in ("export", "") and toks:
            self.ambiente.update(atribuicoes([t for t in toks if t != "export"]))
        if verbo in ("curl", "wget"):
            baixados.update(str(p) for v, p, _ in escritas_do_comando(verbo, args, base) if p)
        return novo_cwd(toks, base)

    def perguntas_do_comando(self, s, sudo, opcoes, verbo, args, base, baixados):
        perguntas, conf = self.perguntas, self.conf
        nome = verbo.rstrip("0123456789.")
        if verbo in CLIENTES_SQL:  # com ou sem sudo, o SQL decide: só leitura ou só banco de teste passa
            sql = motivo_sql(verbo, args, s, conf)
            if sql:
                perguntas.append(sql)
        elif sudo and not sudo_so_le(opcoes, verbo, args):
            perguntas.append(f"`sudo {verbo or ' '.join(opcoes)}` não está na lista de leitura: como administrador, nada mais confere o comando")
        elif not sudo and verbo in ("systemctl", "service") and not servico_livre(verbo, args):
            perguntas.append(f"`{verbo} {' '.join(posicionais(args)[:2])}` muda um serviço da máquina")
        elif not sudo and verbo == "mysqladmin" and not sudo_so_le([], verbo, args):
            perguntas.append("`mysqladmin` fora da lista de leitura muda o servidor do banco")
        agenda = motivo_agenda(verbo, args)
        if agenda:
            perguntas.append(agenda)
        if verbo not in TRATADOS and not e_leitura(verbo, args):
            p = pasta_do_sistema_tocada(args, base)
            if p:
                perguntas.append(f"`{verbo}` não está na lista de leitura e roda sobre pasta do sistema ({p})")
        instala = motivo_instalacao(verbo, args, base)
        if instala:
            perguntas.append(instala + ". Registre no changelog de infra: o quê, versão, por quê e como tirar")
        banco = motivo_artisan(palavras_do_comando(s), base, conf, self.ambiente)
        if banco:
            perguntas.append(banco)
        if not sudo and chama_sudo(verbo, args, base):
            perguntas.append("o script chama `sudo`: o que ele faz como administrador não passa pelas guardas")
        roda = nome in INTERPRETES or verbo in ("source", ".")
        if roda and any(v in ("curl", "wget") for d in s["dentro"] for v in verbos_de(d)):
            perguntas.append("baixa um script da internet e roda direto (`$(curl ...)` ou `<(curl ...)`)")
        alvo = next((a for a in args if not a.startswith("-")), "") if roda else verbo
        if baixados and alvo and str(resolver(alvo, base)) in baixados:
            perguntas.append("baixa um script da internet e roda em seguida")
        if verbo == "git":
            decisao, motivo = motivo_git(args, base, self.texto, conf)
            if decisao == "deny":
                self.nega = motivo
            elif decisao == "ask":
                perguntas.append(motivo)


def motivo_de_caminho(p, verbo, recursivo, livres, prod):
    if em_alguma(p, raizes_sistema()):
        return f"`{verbo}` grava em pasta do sistema ({p})"
    if no_claude(p):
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
    agente = dados.get("agent_type")
    relatorios = livres + [(Path.home() / "docs").resolve()]  # o relatório do qa e do revisor-seg vai em ~/docs
    if nome in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        p = resolver(ti.get("file_path") or ti.get("notebook_path") or "", cwd)
        if agente in SO_LEITURA and (p is None or not em_alguma(p, relatorios)):
            return "deny", (f"o agente `{agente}` é só leitura e não edita {p or 'arquivo'}. Devolva ao gerente o que precisa "
                            "mudar; relatório, só na pasta temporária ou em ~/docs.")
        motivo = motivo_de_caminho(p, nome, False, livres, None) if p else None
        return ("ask", motivo) if motivo else (None, "")
    if nome != "Bash" or not isinstance(ti.get("command"), str) or not ti["command"].strip():
        return None, ""
    cmd, conf = ti["command"], config()
    analise = Analise(conf)
    analise.rodar(cmd, cwd)
    achadas, perguntas = analise.achadas, analise.perguntas
    if agente in SO_LEITURA:
        for verbo, p, _ in achadas:
            if verbo.startswith("git ") and verbo[4:] in GIT_LEITOR_PODE:
                continue
            if p is not None and not em_alguma(p, relatorios):
                return "deny", (f"o agente `{agente}` é só leitura e este comando grava (`{verbo}` em {p}). Devolva ao gerente "
                                "o que precisa mudar; arquivo de apoio, só na pasta temporária.")
    if analise.nega:
        return "deny", analise.nega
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
