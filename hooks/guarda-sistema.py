#!/usr/bin/env python3
"""PreToolUse (Bash e Edit|Write|MultiEdit|NotebookEdit): o que mexe no sistema passa pelo dono.

Fecha o que o fiscal dos agentes provou em 25/12/2026 que os outros hooks deixavam passar sem pergunta. Regra geral: lista do
que só LÊ; o resto, com `sudo` ou sobre pasta do sistema, pergunta. O comando é lido por um analisador de shell (aspas, `;`,
`&&`, `|`, `( )`, `$( )`, crase, `<( )`, redirecionamento, heredoc e `sh -c`), com a pasta atual seguida por `cd`.
PERGUNTA (o dono decide na tela):
- `sudo` fora da lista de leitura. journalctl, dmesg, ss e blkid só com opção que lê; find só com teste e `-exec` de leitura;
  crontab só `-l`. Passam o `deploy.sh` da pasta de produção do config e o serviço de staging. Subcomando é lido pulando só
  opções conhecidas.
- Serviço: só passam leitura, `reload` e restart/stop/start de staging (systemctl, service e /etc/init.d). Agendamento (`crontab` sem `-l`,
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
- Script ou código embutido (python -c, heredoc, `sh -c`) que chama `sudo` ou grava na produção ou no sistema; código
  embutido que cita caminho da produção, grave ou não.
- Comando que não dá para conferir em 3,5 s.
- `git push` com commit de outro autor, quando o config tem "autor_git".
NEGA (e diz o caminho):
- Agente só leitura (qa, revisor-seg, investigador, fiscal) gravando, pelo shell ou por Edit/Write, fora da pasta temporária,
  de ~/testes (área de teste do `kit area`; se ~/testes for atalho, não vale) e de ~/docs (ali não apaga). Do git ele lê,
  troca de branch sem descartar, faz pull e trabalha numa cópia da área de teste; `-c` que roda comando, não.
- Qualquer agente gravando, movendo ou apagando `docs/aprovacoes.md` pelo shell (o ok do dono vem do botão).
- `git commit` com assinatura de IA quando o config tem "commit_sem_ia": true, ou com autor diferente de "autor_git".
Leitura e o trabalho normal na pasta de desenvolvimento passam. É filtro do texto do comando, e sem rodar nada ele segue,
dentro do mesmo comando: variável definida e usada (`D=/etc; touch $D/x`, `export`, `for`), link criado por `ln`, `$( )` e
crase de resultado previsível (echo, printf, pwd, dirname, basename, realpath, mktemp, find, grep -l, git rev-parse
--show-toplevel; no resto vale o começo do caminho já escrito) e `xargs` (os alvos vêm de quem alimenta o cano).
Escapam: variável do ambiente ou de comando anterior, nome que só existe rodando (`cat lista | xargs`, `while read`) e
arquivo chamado por outro arquivo. Nunca trava a sessão: entrada ilegível sai calada; erro na análise vira pergunta."""
import fnmatch
import functools
import glob
import importlib.util
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path

INICIO = time.monotonic()
PRAZO_S = 3.5  # o settings.json dá 5 s ao hook: passar disso deixaria o comando rodar sem resposta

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
INTERPRETES = ("python", "python3", "py", "php", "node", "perl", "ruby", "bash", "sh", "zsh", "dash")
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
# Leem ou filtram, mas têm opção ou segundo arquivo que grava: o alvo vem de `escritas_no_lugar`
COMPACTADORES = {"gzip", "gunzip", "xz", "unxz", "bzip2", "bunzip2", "zstd", "unzstd", "lz4", "compress", "uncompress", "brotli"}
EDITORES = {"ex", "vi", "vim", "nvim", "view", "ed", "nano", "pico", "emacs"}
SAIDA_CONFERIDA = COMPACTADORES | {"sort", "uniq", "zip", "split", "csplit", "ssh-keygen", "tree", "xxd", "sqlite3", "yq"}
# Agente só leitura: quem roda código, teste ou fala com um serviço pode receber arquivo do projeto
EXECUTORES = set(INTERPRETES) | set(CLIENTES_SQL) | {
    "npm", "npx", "pnpm", "yarn", "bun", "bunx", "composer", "make", "just", "artisan", "pip", "pytest", "phpunit", "pest",
    "phpstan", "psalm", "eslint", "tsc", "vue-tsc", "ruff", "mypy", "flake8", "pylint", "jest", "vitest", "playwright",
    "shellcheck", "phpcs", "yamllint", "actionlint", "hadolint", "stylelint", "go", "cargo", "dotnet", "mvn", "gradle",
    "gradlew", "tox", "nox", "docker", "docker-compose", "podman", "ssh", "gh", "kill", "pkill", "openssl", "xmllint",
    "nginx", "chromium", "chromium-browser", "google-chrome"}
SO_CONFERE = {"pint": ("--test",), "black": ("--check", "--diff"), "isort": ("--check", "--check-only", "--diff"),
              "prettier": ("--check", "-c", "-l", "--list-different")}
REESCREVE = {"--fix", "--write", "--fix-only", "--unsafe-fixes"}
APAGA = {"rm", "rmdir", "unlink", "shred", "mv", "find", "truncate"}  # o agente só leitura não usa em ~/docs
SUDO_LEITURA_SUB = {  # comando: subcomandos que só leem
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
# Serviço: só passa o que está aqui (ou restart/stop/start de unidade de staging); verbo ou opção desconhecidos perguntam
SYSTEMCTL_PODE = SUDO_LEITURA_SUB["systemctl"] | {"is-system-running", "list-jobs", "list-machines", "list-automounts",
                                                 "list-paths", "show-environment", "help", "reload"}
OPCOES_SYSTEMCTL = ("alqrfhiT", "pPHMtons", {
    "--user", "--system", "--global", "--no-pager", "--no-legend", "--no-block", "--plain", "--full", "--all", "--quiet",
    "--failed", "--recursive", "--now", "--show-types", "--value", "--no-ask-password", "--reverse", "--after", "--before",
    "--with-dependencies", "--no-wall", "--no-reload", "--no-warn", "--wait", "--help", "--version", "--dry-run",
    "--force", "--show-transaction", "--read-only", "--runtime"}, {
    "--property", "--host", "--machine", "--type", "--state", "--output", "--lines", "--job-mode", "--kill-whom",
    "--kill-who", "--signal", "--what", "--root", "--image", "--preset-mode", "--timestamp", "--check-inhibitors"})
# Opções que podem vir ANTES do subcomando: (curtas sem valor, curtas com valor, longas sem valor, longas com valor)
ANTES_DO_SUB = {
    "docker": ("D", "lHc", {"--debug", "--tls", "--tlsverify"}, {"--log-level", "--host", "--context"}),
    "podman": ("", "", set(), {"--log-level"}),
    "apt": ("qav", "", {"--quiet", "--installed", "--upgradable", "--all-versions", "--no-all-versions", "--verbose"}, set()),
    "apt-cache": ("qa", "", {"--quiet", "--all-versions"}, set()),
    "apt-get": ("q", "", {"--quiet"}, set()),
    "nft": ("anjsy", "", set(), set()),
    "mysqladmin": ("vs", "uhPSp", {"--verbose", "--silent", "--password"}, {"--user", "--host", "--port", "--socket"}),
}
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

LIT = ""  # o `$` que o bash não expande (aspas simples ou `\$`): volta a ser `$` depois da troca das variáveis
RX_VAR = re.compile(r"\$(?:\{([A-Za-z_]\w*)(?::?[-=?][^{}]*)?\}|([A-Za-z_]\w*))")
RX_ATRIBUI = re.compile(r"([A-Za-z_]\w*)=(.*)", re.S)
ITEM = "item-da-lista"  # nome que só se sabe rodando (saída do find, curinga de um `for`): algo DENTRO da pasta
MAX_VARIANTES = 50
ATALHOS = {}  # links criados pelo próprio comando (`ln`): caminho do link -> destino. O disco ainda não os tem.
XARGS_COM_VALOR = "adEILnPs"
XARGS_LONGAS = {"--arg-file", "--delimiter", "--max-args", "--max-procs", "--max-chars", "--process-slot-var"}
FILTROS = {"grep", "egrep", "fgrep", "zgrep", "rg", "sort", "uniq", "head", "tail", "cat", "tee", "tr", "cut", "sed", "awk",
           "shuf", "tac"}  # no cano, só repassam os nomes de quem veio antes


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


def seguir_atalhos(caminho, o_proprio):
    """Troca o trecho que passa por um link criado no próprio comando. `o_proprio`: o link em si também é seguido (rm, mv e
    `ln -n` mexem no link, não no destino)."""
    for _ in range(8):
        for link in sorted(ATALHOS, key=len, reverse=True):
            if caminho.startswith(link + os.sep) or (o_proprio and caminho == link):
                caminho = os.path.normpath(ATALHOS[link] + caminho[len(link):])
                break
        else:
            break
    return caminho


def resolver(caminho, base, segue=True):
    """Caminho absoluto e resolvido; None se depende de variável ou crase, ou se é relativo e a pasta atual não se sabe
    (base None, depois de `cd $VAR`). Curinga: vale a pasta antes dele. $HOME e ${HOME} no começo valem como ~."""
    if caminho:
        caminho = re.sub(r"^\$(\{HOME\}|HOME)(?=/|$)", "~", caminho)
    if not caminho or re.search(r"[$`]", caminho):
        return None
    if base is None and not caminho.startswith(("/", "~")):
        return None
    segue = segue or caminho.endswith("/")
    m = re.search(r"[*?\[{]", caminho)
    if m:
        antes = caminho[:m.start()]
        caminho = antes if antes.endswith("/") else os.path.dirname(antes)
        if not caminho:
            caminho = "."
    try:
        inteiro = os.path.normpath(os.path.join(base or "/", os.path.expanduser(caminho)))
        return Path(seguir_atalhos(inteiro, segue)).resolve()
    except (OSError, RuntimeError, ValueError):
        return None


def sensivel(p):
    """Sistema, regras do Claude ou produção: basta o começo do caminho para perguntar."""
    if em_alguma(p, raizes_sistema()) or no_claude(p):
        return True
    prod = gp.pasta_prod()
    return bool(prod) and gp.em_producao(str(p), prod, None, gp.nomes_de_staging())


def e_aprovacoes(p):
    """docs/aprovacoes.md (o ok durável do dono), de qualquer projeto e da home."""
    return p.name.lower() == "aprovacoes.md" and p.parent.name.lower() == "docs"


def primeira_chave(texto):
    """(início, fim, opções) do primeiro `{a,b}` ou `{1..3}` que o bash expande; None se não há."""
    for i, c in enumerate(texto):
        if c != "{":
            continue
        fundo, cortes = 0, [i]
        for j in range(i, len(texto)):
            fundo += {"{": 1, "}": -1}.get(texto[j], 0)
            if texto[j] == "," and fundo == 1:
                cortes.append(j)
            if fundo:
                continue
            if len(cortes) > 1:
                cortes.append(j)
                return i, j + 1, [texto[a + 1:b] for a, b in zip(cortes, cortes[1:])]
            m = re.fullmatch(r"(-?\d+|[A-Za-z])\.\.(-?\d+|[A-Za-z])(?:\.\.-?\d+)?", texto[i + 1:j])
            if m and m[1].isalpha() == m[2].isalpha():
                numero, volta = (ord, chr) if m[1].isalpha() else (int, str)
                a, b = sorted((numero(m[1]), numero(m[2])))
                return i, j + 1, [volta(n) for n in range(a, b + 1)] if b - a < MAX_VARIANTES else ["*"]
            break
    return None


def expandir_chaves(texto):
    """O que o bash faz com as chaves, inclusive aninhadas. Passou de MAX_VARIANTES: cada chave vira `*`."""
    prontos, fila = [], [texto]
    while fila:
        if len(prontos) + len(fila) > MAX_VARIANTES:
            n = 1
            while n:
                texto, n = re.subn(r"\{[^{}]*(?:,|\.\.)[^{}]*\}", "*", texto)
            return [texto]
        atual = fila.pop()
        chave = primeira_chave(atual)
        if chave is None:
            prontos.append(atual)
        else:
            ini, fim, opcoes = chave
            fila += [atual[:ini] + o + atual[fim:] for o in opcoes]
    return prontos


def casa_o_trecho(padrao, nome):
    """Um trecho com curinga contra um nome, como o bash: `*` não pega nome que começa com ponto."""
    if nome.startswith(".") and not padrao.startswith("."):
        return False
    return fnmatch.fnmatchcase(nome, padrao)


def protegidos_que_casam(padrao):
    """O curinga não casa arquivo nenhum agora: compara o próprio padrão com o que é protegido."""
    partes = Path(os.path.normpath(padrao)).parts
    saida = []
    if len(partes) > 2 and casa_o_trecho(partes[-1].lower(), "aprovacoes.md") and casa_o_trecho(partes[-2].lower(), "docs"):
        saida.append(Path(*partes[:-2], "docs", "aprovacoes.md"))
    raizes = raizes_sistema() + sorted(bases_do_claude()) + arquivos_de_regra()
    prod = gp.pasta_prod()
    if prod:
        raizes.append(Path(prod).expanduser())
    for raiz in raizes:
        if len(partes) >= len(raiz.parts) and all(casa_o_trecho(a, b) for a, b in zip(partes, raiz.parts)):
            p = Path(raiz, *partes[len(raiz.parts):])
            if sensivel(p):
                saida.append(p)
    return saida


def alvos_do_curinga(caminho, base):
    """O que o curinga e as chaves alcançam (`~/.cla*/settings.json`, `docs/{a,b}.md`), só o que importa: regras,
    sistema, produção e aprovações."""
    if not caminho:
        return []
    caminho = re.sub(r"^\$(\{HOME\}|HOME)(?=/|$)", "~", caminho)
    if not re.search(r"[*?\[{]", caminho) or re.search(r"[$`\x00]", caminho):
        return []
    saida = []
    for um in expandir_chaves(caminho):
        padrao = os.path.expanduser(um)
        if not os.path.isabs(padrao):
            if base is None:
                continue
            padrao = os.path.join(base, padrao)
        if re.search(r"[*?\[]", padrao):
            achados = list(itertools.islice(glob.iglob(padrao), MAX_VARIANTES))
            if not achados:
                saida += protegidos_que_casam(padrao)
                pai, nome = os.path.split(padrao)
                if not re.search(r"[*?\[]", nome):  # o arquivo ainda não existe: vale a pasta que o curinga casa
                    achados = [os.path.join(d, nome) for d in itertools.islice(glob.iglob(pai), MAX_VARIANTES)]
        else:
            achados = [] if um == caminho else [padrao]
        for achado in achados:
            p = resolver(achado, base)
            if p is not None and (sensivel(p) or e_aprovacoes(p)):
                saida.append(p)
    return saida


def pode_ser_aprovacoes(caminho, base):
    """O nome de origem é `aprovacoes.md`, ou o curinga ou as chaves podem dar nele."""
    if os.path.basename(caminho) == "aprovacoes.md":
        return True
    if not re.search(r"[*?\[{]", caminho) or "\x00" in caminho:
        return False
    for um in expandir_chaves(caminho):
        padrao = os.path.join(glob.escape(base or "."), os.path.expanduser(um))
        achados = itertools.islice(glob.iglob(padrao), MAX_VARIANTES) if re.search(r"[*?\[]", um) else ()
        nomes = [os.path.basename(x) for x in achados] or [os.path.basename(um)]
        if any(casa_o_trecho(n, "aprovacoes.md") for n in nomes):
            return True
    return False


def arquivos_do_w(args):
    """Os arquivos que o programa do sed grava: comandos `w` e `W` e a marca `w` do `s///`."""
    programas, primeiro, de_arquivo, k = [], None, False, 0
    while k < len(args):
        a = args[k]
        curta = re.match(r"-[nErszu]*([efl])(.*)", a, re.S)
        longa, igual, valor = a.partition("=")
        if a == "--":
            primeiro = primeiro if primeiro is not None else next(iter(args[k + 1:]), None)
            break
        if curta or longa in ("--expression", "--file", "--line-length"):
            tipo = curta[1] if curta else {"--expression": "e", "--file": "f", "--line-length": "l"}[longa]
            valor = curta[2] if curta else valor
            if not (valor or igual and not curta):
                k += 1
                valor = args[k] if k < len(args) else ""
            if tipo == "e":
                programas.append(valor)
            de_arquivo = de_arquivo or tipo == "f"
        elif not a.startswith("-") and primeiro is None:
            primeiro = a
        k += 1
    if not programas and not de_arquivo and primeiro is not None:
        programas = [primeiro]
    return nomes_do_w("\n".join(programas))


RX_COLCHETE = re.compile(r"\[\^?\]?(?:\[[:.=]\w+[:.=]\]|[^\]\n])*\]")  # no colchete, `\` é letra comum


def nomes_do_w(programa):
    saida, i, n = [], 0, len(programa)

    def fim_da_linha(k):
        achado = programa.find("\n", k)
        return n if achado < 0 else achado

    def depois_de(delimitador, k, regex=False):
        while k < n and programa[k] != delimitador:
            colchete = RX_COLCHETE.match(programa, k) if regex and programa[k] == "[" else None
            k = colchete.end() if colchete else k + (2 if programa[k] == "\\" else 1)  # `[/]` não fecha o trecho
        return k + 1

    while i < n:
        c = programa[i]
        if c == "/" or (c == "\\" and i + 1 < n):  # endereço por expressão
            i = depois_de("/" if c == "/" else programa[i + 1], i + 1 if c == "/" else i + 2, True)
            while i < n and programa[i] in "IM":
                i += 1
        elif c in "sy" and i + 1 < n:
            delimitador = programa[i + 1]
            i = depois_de(delimitador, depois_de(delimitador, i + 2, c == "s"))
            if c == "s":
                i += len(re.compile(r"[ \tgpeiImM0-9]*").match(programa, min(i, n))[0])
                if programa[i:i + 1] == "w":
                    saida.append(programa[i + 1:fim_da_linha(i)].strip())
                    i = fim_da_linha(i)
        elif c in "wW":
            saida.append(programa[i + 1:fim_da_linha(i)].strip())
            i = fim_da_linha(i)
        elif c in "aic":  # o texto segue enquanto a linha acaba em `\`
            i = fim_da_linha(i)
            while i < n and programa[i - 1] == "\\":
                i = fim_da_linha(i + 1)
        elif c in "rRe#":
            i = fim_da_linha(i)
        elif c in ":btT":
            i += len(re.compile(r"[ \t]*[^;\n \t}]*").match(programa, i + 1)[0]) + 1  # o rótulo acaba no espaço
        else:
            i += 1
    return [s for s in saida if s]


def saida_do_git(resto):
    """O arquivo que `git ... --output` ou `git archive -o` grava."""
    saida = valor_de_opcao(resto, ("--output",))
    if not saida and resto[:1] == ["archive"]:
        saida = valor_de_opcao(resto[1:], ("-o",))
    return saida


def posicionais_de(args, com_valor=()):
    """Os posicionais, pulando o valor das opções de `com_valor`."""
    saida, i = [], 0
    while i < len(args):
        a = args[i]
        if a == "--":
            return saida + list(args[i + 1:])
        if a in com_valor:
            i += 2
            continue
        if not a.startswith("-") or a == "-":
            saida.append(a)
        i += 1
    return saida


def posicionais_conhecidos(args, curtas, com_valor, longas, longas_com_valor, so_o_primeiro=False):
    """Os posicionais quando toda opção é conhecida; None se há uma que não sei ler (não dá para saber qual é o
    subcomando). `p` com valor só colado (`-pSENHA`). `so_o_primeiro`: o que vem depois do subcomando não é conferido."""
    saida, i = [], 0
    while i < len(args):
        a = args[i]
        if a == "--":
            return saida + list(args[i + 1:])
        if a.startswith("--"):
            nome, igual, _ = a.partition("=")
            if nome in longas_com_valor:
                i += 1 if igual else 2
                continue
            if nome not in longas:
                return None
        elif a.startswith("-") and len(a) > 1:
            for k, c in enumerate(a[1:], 1):
                if c in com_valor:
                    if k == len(a) - 1 and c != "p":
                        i += 1
                    break
                if c not in curtas:
                    return None
        else:
            saida.append(a)
            if so_o_primeiro:
                break
        i += 1
    return saida


def escritas_no_lugar(verbo, args):
    """Os arquivos que o comando grava por conta própria (saída de -o, segundo arquivo, compactar no lugar, editor)."""
    saidas = []
    if verbo in COMPACTADORES:
        if not any(a in ("--stdout", "--to-stdout", "--test", "--list") or re.fullmatch(r"-[A-Za-z0-9]*[ctl][A-Za-z0-9]*", a)
                   for a in args):
            destino = valor_de_opcao(args, ("-o",)) if verbo in ("zstd", "unzstd", "brotli") else None
            saidas = [destino] if destino else posicionais_de(args, ("-S", "--suffix", "-T", "--threads"))
    elif verbo == "sort":
        saidas = [valor_de_opcao(args, ("-o", "--output"))]
    elif verbo == "tree":
        saidas = [valor_de_opcao(args, ("-o",))]
    elif verbo == "uniq":
        saidas = posicionais_de(args, ("-f", "-s", "-w"))[1:2]
    elif verbo == "xxd":
        saidas = posicionais_de(args, ("-s", "-l", "-c", "-g", "-o", "-n"))[1:2]
    elif verbo in EDITORES:
        com_valor = [a for a in args if re.fullmatch(r"-[A-Za-z]*[cSuUiTw]", a)] if verbo in ("ex", "vi", "vim", "nvim", "view") else []
        saidas = [a for a in posicionais_de(args, com_valor) if not a.startswith("+")]
    elif verbo in ("sponge", "dos2unix", "unix2dos"):
        saidas = posicionais(args)
    elif verbo == "zip":
        saidas = posicionais_de(args, ("-b", "-n", "-t", "-tt"))[:1]
    elif verbo == "split":
        pos = posicionais_de(args, ("-l", "-b", "-n", "-a", "-C", "--additional-suffix", "--filter"))
        saidas = pos[1:2] or ["./x"]
    elif verbo == "csplit":
        saidas = [valor_de_opcao(args, ("-f", "--prefix")) or "./xx"]
    elif verbo == "sqlite3" and not any(a in ("-readonly", "--readonly") for a in args):
        saidas = posicionais_de(args, ("-cmd", "-separator", "-init", "-newline", "-nullvalue"))[:1]
    elif verbo == "openssl":
        saidas = [args[k + 1] for k, a in enumerate(args[:-1]) if a in ("-out", "-keyout", "-writerand")]
    elif verbo == "ssh-keygen" and not any(re.fullmatch(r"-[A-Za-z]*[lyFBY][A-Za-z]*", a) for a in args):
        saidas = [valor_de_opcao(args, ("-f",))]
    elif verbo in ("awk", "gawk") and "inplace" in args:
        pos = [a for a in posicionais_de(args, ("-F", "-v", "-f")) if a != "inplace"]
        saidas = pos if "-f" in args else pos[1:]
    elif verbo == "yq" and any(a in ("-i", "--inplace") for a in args):
        saidas = posicionais(args)[1:]
    return [x for x in saidas if x and x not in ("-", ":memory:")]


def comandos_do_find(args):
    """Os comandos de cada `-exec`/`-ok`, com `{}` trocado por um item de dentro de cada pasta procurada."""
    raizes, i = [], 0
    while i < len(args) and args[i] not in ("(", ")", "!") and (not args[i].startswith("-") or args[i] in ("-H", "-L", "-P")):
        if args[i] not in ("-H", "-L", "-P"):
            raizes.append(args[i])
        i += 1
    while i < len(args):
        if args[i] in ("-exec", "-execdir", "-ok", "-okdir"):
            j = i + 1
            while j < len(args) and args[j] not in (";", "+"):
                j += 1
            for r in (raizes or ["."])[:5]:
                yield [x.replace("{}", r.rstrip("/") + "/" + ITEM) for x in args[i + 1:j]]
            i = j
        i += 1


def alvo(caminho, base, segue=True):
    """`resolver` para quem grava: se o fim depende de algo que só se sabe rodando (`/etc/x-$(date)`), vale a pasta já
    escrita, e só quando ela é sensível (senão `rm -rf build-$V` viraria "apagar a pasta atual")."""
    p = resolver(caminho, base, segue)
    if p is not None or not caminho:
        return p
    caminho = re.sub(r"^\$(\{HOME\}|HOME)(?=/|$)", "~", caminho)
    m = re.search(r"[$`]", caminho)
    if not m or not m.start():
        return None
    antes = caminho[:m.start()]
    p = resolver(antes if antes.endswith("/") else os.path.dirname(antes) or ".", base, segue)
    return p if p is not None and sensivel(p) else None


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


@functools.lru_cache(maxsize=None)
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


@functools.lru_cache(maxsize=None)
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


def area_de_teste():
    """~/testes (`kit area`), onde o agente só leitura também grava; nada se for atalho ou se o kit_area faltar."""
    try:
        from kit_area import raiz_segura
        p = raiz_segura()
    except Exception:
        return []
    return [p] if p else []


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


# intérprete: (letras que trazem o código, letras que levam outro valor e encerram o grupo)
LETRA_DO_CODIGO = {"python": ("c", "mWXQ"), "php": ("r", "dfcz"), "node": ("ep", "r"), "perl": ("eE", "IMm"), "ruby": ("e", "IrC")}


def codigo_embutido(verbo, args):
    """O texto de `python -c`, `php -r`, `node -e`, `python -Ic`... (None se o comando não é isso)."""
    letras = LETRA_DO_CODIGO.get(verbo.rstrip("0123456789."))
    if not letras:
        return None
    do_codigo, com_valor = letras
    for i, a in enumerate(args):
        if a.startswith(("--eval=", "--print=")):
            return a.split("=", 1)[1]
        seguinte = args[i + 1] if i + 1 < len(args) else None
        if a in ("--eval", "--print"):
            return seguinte
        if a.startswith("--") or not a.startswith("-"):
            continue
        for k, c in enumerate(a[1:], 1):
            if c in do_codigo:
                return a[k + 1:] or seguinte
            if c in com_valor:
                break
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
                buf.append(s[i + 1].replace("$", LIT))
            i += 2
        elif c == "'":
            j = s.find("'", i + 1)
            j = n if j < 0 else j
            buf.append(s[i + 1:j].replace("$", LIT))
            i = j + 1
        elif s.startswith("$'", i):
            j = i + 2
            while j < n and s[j] != "'":
                j += 2 if s[j] == "\\" else 1
            buf.append(s[i + 2:j].encode("utf-8", "replace").decode("unicode_escape", "replace").replace("$", LIT))
            i = j + 1
        elif c == '"':
            i += 1
            while i < n and s[i] != '"':
                d = s[i]
                if d == "\\" and i + 1 < n and s[i + 1] in '$`"\\\n':
                    if s[i + 1] != "\n":
                        buf.append(s[i + 1].replace("$", LIT))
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
        else:
            cano = cano or atual["cano"]  # `a |` com o resto na linha de baixo continua sendo cano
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
                    pendentes.append((atual, alvo.replace(LIT, "$"), op == "<<-"))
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
    destino = next((a for a in toks[1:] if not a.startswith("-")), "~")
    if destino == "-":
        return None
    p = alvo(destino, base)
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


GIT_SEM_VALOR = {"--no-pager", "-P", "-p", "--paginate", "--no-optional-locks", "--bare", "--no-replace-objects",
                 "--literal-pathspecs", "--glob-pathspecs", "--noglob-pathspecs", "--icase-pathspecs", "--no-lazy-fetch",
                 "--no-advice", "--html-path", "--man-path", "--info-path", "--exec-path", "--version", "--help", "-v", "-h"}
GIT_COM_VALOR = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--super-prefix"}


def git_partes(args, base):
    """(pasta depois dos -C, pastas de --git-dir e --work-tree, ajustes de -c, opção desconhecida, [subcomando, ...])."""
    pasta, outras, ajustes, estranho, i = base, [], [], None, 0
    while i < len(args) and args[i].startswith("-"):
        nome, igual, valor = args[i].partition("=")
        if nome in GIT_COM_VALOR:
            if not igual:
                i += 1
                valor = args[i] if i < len(args) else ""
            if nome == "-C":
                p = resolver(valor, pasta)
                pasta = str(p) if p is not None else None
            elif nome in ("--git-dir", "--work-tree"):
                outras.append(valor)
            elif nome in ("-c", "--config-env"):
                ajustes.append(valor)
        elif nome not in GIT_SEM_VALOR:
            estranho = args[i]
        i += 1
    return pasta, outras, ajustes, estranho, list(args[i:])


GIT_SO_LE = {"status", "log", "diff", "show", "rev-parse", "rev-list", "ls-files", "ls-tree", "ls-remote", "blame",
             "annotate", "shortlog", "describe", "name-rev", "cat-file", "for-each-ref", "show-ref", "show-branch",
             "merge-base", "grep", "count-objects", "fsck", "verify-commit", "verify-tag", "check-ignore", "check-attr",
             "var", "range-diff", "diff-tree", "diff-index", "diff-files", "whatchanged", "cherry", "archive", "version",
             "help"}


def git_so_le(sub, args):
    """O subcomando, com essas opções, só lê? (`fetch` sem refspec com `:` só atualiza o que é do remoto.)"""
    if sub in GIT_SO_LE:
        return True
    pos = [a for a in args if not a.startswith("-")]
    opc = {a.split("=", 1)[0] for a in args if a.startswith("-")}
    if sub == "branch":
        if opc & {"--delete", "--move", "--copy", "--force", "--set-upstream-to", "--unset-upstream", "--edit-description",
                  "--track"} or any(re.fullmatch(r"-[A-Za-z]*[dDmMcCfut][A-Za-z]*", a) for a in args):
            return False
        return not pos or bool(opc & {"--list", "-l", "--contains", "--no-contains", "--merged", "--no-merged", "--points-at"})
    if sub == "tag":
        if opc & {"-d", "--delete", "-f", "--force", "-a", "--annotate", "-s", "-m", "-F", "-u"}:
            return False
        return not pos or bool(opc & {"-l", "--list", "--contains", "--points-at", "--merged", "--no-merged", "-v", "--verify"}) \
            or any(a.startswith("-n") for a in args)
    if sub == "remote":
        return not pos or pos[0] in ("show", "get-url")
    if sub == "config":
        if opc & {"--add", "--unset", "--unset-all", "--replace-all", "--rename-section", "--remove-section", "--edit", "-e"}:
            return False
        pos = posicionais_de(args, ("--file", "-f", "--type", "--default", "--blob"))
        if opc & {"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--list", "-l", "--get-color", "--get-colorbool"} \
                or pos[:1] in (["get"], ["list"]):
            return True
        return len(pos) <= 1 and pos[:1] not in (["edit"],)
    if sub == "stash":
        return args[:1] in (["list"], ["show"])
    if sub == "worktree":
        return args[:1] == ["list"]
    if sub == "reflog":
        return not pos or pos[0] not in ("expire", "delete", "drop")
    if sub == "notes":
        return not pos or pos[0] in ("list", "show")
    if sub == "submodule":
        return not pos or pos[0] in ("status", "summary")
    if sub == "fetch":
        return not opc & {"-f", "--force"} and not any(":" in p for p in pos[1:])
    return False


# -c que só muda a aparência ou o autor; o resto (alias, pager, hooksPath, diff.external...) pode rodar comando
RX_AJUSTE_INOFENSIVO = re.compile(r"(?i)(?:color\.[\w.]+|core\.(?:quotepath|abbrev|autocrlf|filemode|safecrlf)|log\.(?:date|"
                                  r"decorate)|diff\.(?:renames|noprefix)|safe\.directory|user\.(?:name|email)|advice\.\w+|"
                                  r"init\.defaultbranch)(?:=.*)?|core\.pager=(?:cat)?")


def motivo_git_do_leitor(args, base, livres):
    """O que o agente só leitura pode do git: ler, trocar de branch sem descartar, puxar, ver o stash e trabalhar numa
    cópia dentro das pastas livres. None se pode; senão o motivo."""
    pasta, outras, ajustes, estranho, resto = git_partes(args, base)
    if estranho:
        return f"`git {estranho}` é uma opção que não conheço"
    for a in ajustes:
        if not RX_AJUSTE_INOFENSIVO.fullmatch(a):
            return f"`git -c {a.split('=', 1)[0]}` pode rodar um comando"
    if not resto:
        return None
    sub, args = resto[0], resto[1:]

    def livre(caminho, onde=pasta):
        p = resolver(caminho, onde) if caminho else None
        return p is not None and em_alguma(p, livres)

    saida = saida_do_git(resto)
    if saida and not livre(saida):
        return f"`git {sub}` grava em {saida}"
    opc = {a.split("=", 1)[0] for a in args if a.startswith("-")}
    if git_so_le(sub, args):
        return None
    if sub == "pull" and not opc & {"-f", "--force"} and not any(":" in a for a in args if not a.startswith("-")):
        return None
    if sub in ("checkout", "switch") and git_so_troca_de_branch(resto, pasta):
        return None
    if sub in ("clone", "init"):
        pos = posicionais_de(args, ("-b", "--branch", "--depth", "-o", "--origin", "--reference", "-c", "--config"))
        if sub == "clone":
            destino = pos[1] if len(pos) > 1 else (pos[0].rstrip("/").rsplit("/", 1)[-1] if pos else "")
        else:
            destino = pos[0] if pos else "."
        return None if livre(destino) else f"`git {sub}` grava fora das pastas livres"
    if sub == "worktree" and args[:1] in (["add"], ["remove"], ["prune"]):
        pos = posicionais_de(args[1:], ("-b", "-B", "--reason"))
        if args[0] == "prune" or (pos and livre(pos[0])):
            return None
        return f"`git worktree {args[0]}` fora da área de teste"
    onde = [resolver(o, pasta) for o in outras]
    onde = [str(p) if p is not None else None for p in onde] + [pasta]
    fora_da_copia = sub == "push" or (sub == "config" and opc & {"--global", "--system"})
    # numa worktree (o .git é um arquivo), branch, tag, ref e config são os do repositório de origem
    fora_da_copia = fora_da_copia or (pasta is not None and os.path.isfile(os.path.join(pasta, ".git")) and sub in (
        "branch", "tag", "update-ref", "config", "remote", "reflog", "gc", "prune", "symbolic-ref", "notes", "replace"))
    if not fora_da_copia and all(p is not None and livre(p) for p in onde):
        return None
    return f"`git {sub}` grava"


def motivo_do_leitor(verbo, args, base, livres):
    """Agente só leitura: o que ele roda tem de ser leitura, gravação já conferida, teste ou outro serviço."""
    if verbo in ("npx", "bunx") and args and not args[0].startswith("-"):
        verbo, args = args[0].rsplit("/", 1)[-1].split("@")[0], args[1:]
    if not verbo:
        return None
    if verbo in SO_CONFERE:
        if any(a.split("=", 1)[0] in SO_CONFERE[verbo] for a in args):
            return None
        return f"`{verbo}` sem `{SO_CONFERE[verbo][0]}` reescreve arquivos"
    if verbo in EXECUTORES or verbo.rstrip("0123456789.") in EXECUTORES or verbo.endswith((".sh", ".py", ".php")):
        ruff = verbo == "ruff" and args[:1] == ["format"] and not {"--check", "--diff"} & set(args)
        if ruff or any(a.split("=", 1)[0] in REESCREVE for a in args):
            return f"`{verbo}` com essa opção reescreve arquivos"
        return None
    if verbo in TRATADOS or verbo in SAIDA_CONFERIDA | {"find", "sponge", "dos2unix", "unix2dos"} or e_leitura(verbo, args):
        return None
    for a in args:
        valor = a.split("=", 1)[1] if a.startswith("-") and "=" in a else a
        if valor.startswith("-") or "://" in valor:
            continue
        p = resolver(valor, base)
        if p is not None and os.path.exists(p) and not em_alguma(p, livres):
            return f"`{verbo}` não está na lista de leitura e recebe {p}"
    return None


def escritas_do_comando(verbo, args, base):
    """[(verbo, caminho resolvido ou None, recursivo)] de cada gravação explícita do comando (sem redirecionamento)."""
    achadas = []
    pos, opc = posicionais(args), [a for a in args if a.startswith("-")]
    alvo_t = valor_de_opcao(args, ("-t", "--target-directory"))  # cp/mv/install/ln -t PASTA
    curingas = []  # onde o curinga grava de verdade (o destino, no cp)
    destino = None
    if verbo in MUTA_TODOS:
        rec = verbo == "rm" and any(re.fullmatch(r"-[A-Za-z]*[rR][A-Za-z]*|--recursive", o) for o in opc)
        alvos = pos[1:] if verbo in ("chmod", "chown", "chgrp") else pos
        if verbo == "mv" and alvo_t:
            alvos = alvos + [alvo_t]
        do_link = verbo in ("rm", "rmdir", "unlink", "mv")  # no link em si, mexem no link e não no destino
        destino = (alvo_t or (pos[-1] if len(pos) > 1 else None)) if verbo == "mv" else None
        achadas += [("mv (destino)" if verbo == "mv" and destino and k == len(alvos) - 1 else verbo,
                     alvo(a, base, not do_link or (verbo == "mv" and k == len(alvos) - 1)), rec)
                    for k, a in enumerate(alvos)] or [(verbo, None, rec)]
        curingas = alvos
    elif verbo in MUTA_DESTINO:
        destino = alvo_t if alvo_t and verbo in ("cp", "install", "ln") else (pos[-1] if pos else None)
        troca_link = verbo == "ln" and any(re.fullmatch(r"-[A-Za-z]*[nT][A-Za-z]*|--no-(dereference|target-directory)", o)
                                           for o in opc)
        achadas.append((verbo, alvo(destino, base, not troca_link) if destino else None, False))
        curingas = [destino]
    elif verbo in ("curl", "wget", "tar", "unzip", "patch", "mysqldump"):
        curingas = saidas_de_download_e_pacote(verbo, args)
        achadas += [(verbo, alvo(a, base), False) for a in curingas]
    elif verbo in ("sed", "perl") and any(re.fullmatch(r"-[A-Za-z]*i.*|--in-place.*", o) for o in opc):
        achadas += [(verbo + " -i", alvo(a, base), False) for a in pos[1:]] or [(verbo + " -i", None, False)]
        curingas = pos[1:]
    elif verbo == "dd":
        achadas += [("dd", alvo(a[3:], base), False) for a in args if a.startswith("of=")]
    elif verbo == "find":
        if "-delete" in args or any(a in MUTA_TODOS for a in args):
            achadas.append(("find", alvo(pos[0], base) if pos else None, False))
        achadas += [("find " + a, alvo(args[k + 1], base), False) for k, a in enumerate(args[:-1])
                    if a in ("-fprint", "-fprint0", "-fprintf", "-fls")]
    elif verbo == "git":
        pasta, outras, _, estranho, resto = git_partes(args, base)
        if estranho or (resto and not git_so_le(resto[0], resto[1:])):
            nome = "git " + (resto[0] if resto else estranho)
            pastas = [pasta] + [str(resolver(o, pasta) or "") for o in outras]
            achadas += [(nome, resolver(".", p), False) for p in pastas if p != ""]
        saida = saida_do_git(resto)
        if saida:
            achadas.append(("git --output", alvo(saida, pasta), False))
            achadas += [("git --output", p, False) for p in alvos_do_curinga(saida, pasta)]
    elif verbo in CLIENTES_SQL:
        achadas += [(verbo, alvo(a, base), False) for a in ler_sql(verbo, args)[2] if not a.startswith("|")]
    if verbo == "sed":
        achadas += [("sed w", alvo(a, base), False) for a in arquivos_do_w(args)]
    proprias = escritas_no_lugar(verbo, args)
    achadas += [(verbo, alvo(a, base), False) for a in proprias]
    for a in curingas + proprias:
        achadas += [(verbo, p, False) for p in alvos_do_curinga(a, base)]
    if verbo == "ln" or (verbo == "cp" and any(re.fullmatch(r"-[A-Za-z]*[ls][A-Za-z]*|--link|--symbolic-link", o)
                                               for o in opc)):
        # um atalho para o aprovacoes.md deixaria gravar nele por outro nome, no mesmo comando
        for a in pos:
            nomeados = [alvo(a, base)] if os.path.basename(a) == "aprovacoes.md" else alvos_do_curinga(a, base)
            achadas += [(verbo, p, False) for p in nomeados if p is not None and e_aprovacoes(p)]
    if destino:  # `cp x/aprovacoes.md docs/`: o arquivo nasce dentro da pasta
        pasta = alvo(destino, base)
        if pasta is not None and (destino.endswith("/") or os.path.isdir(pasta)):
            achadas += [(verbo, pasta / "aprovacoes.md", False) for a in pos
                        if a != destino and pode_ser_aprovacoes(a, base)]
    return achadas


GIT_DESCARTA = {"-f", "--force", "-p", "--patch", "--ours", "--theirs", "--discard-changes", "-B", "-C", "-m", "--merge",
                "--overwrite-ignore", "--pathspec-from-file", "-t", "--track", "--orphan"}


def git_so_troca_de_branch(resto, pasta):
    """`checkout`/`switch` que só troca de branch, sem descartar nada."""
    args = resto[1:]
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
        saidas += posicionais_de(args, ("-i", "--input", "-o", "--output", "-d", "--directory", "-p", "--strip", "-B", "-D",
                                        "-F", "-z", "-V", "-g", "-r", "--reject-file"))[:1]  # `patch ARQUIVO < d`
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
    return [(verbo + " embutido", alvo(c, base), False) for c in RX_LITERAL.findall(codigo) if caminho_no_codigo(c)]


RX_CODIGO_BANCO = re.compile(r"sqlite|\bPDO\b|mysql|psycopg|pgsql|pg_connect|\.execute\w*\(|->exec\(", re.I)


def motivo_do_codigo(verbo, codigo, base):
    """Código embutido que cita a produção (para qualquer uso: não dá para saber o que o banco ou a biblioteca faz) ou
    que abre banco num caminho do sistema. Vale o texto entre aspas e o caminho absoluto no meio dele (`sqlite:/...`)."""
    if not codigo:
        return None
    prod, sistema = gp.pasta_prod(), raizes_sistema()
    # rodando dentro da produção, o banco vem por nome relativo (`sqlite:database.sqlite`)
    if prod and base and RX_CODIGO_BANCO.search(codigo) and gp.em_producao(str(base), prod, None, gp.nomes_de_staging()):
        return f"código `{verbo}` embutido abre banco dentro da produção ({base})"
    candidatos = {c for c in RX_LITERAL.findall(codigo) if caminho_no_codigo(c)}
    junto = re.sub(r"/{2,}", "/", codigo)
    for raiz in ([prod] if prod else []) + sistema:
        candidatos.update(re.findall(r"(?<![\w.~-])" + re.escape(raiz.as_posix()) + r"(?![\w.-])[^\s'\"();,?#]*", junto))
    for c in sorted(candidatos):
        p = resolver(c, base)
        if p is None:
            continue
        if prod and gp.em_producao(str(p), prod, None, gp.nomes_de_staging()):
            return f"código `{verbo}` embutido usa um caminho da produção ({p})"
        if em_alguma(p, sistema) and RX_CODIGO_BANCO.search(codigo):
            return f"código `{verbo}` embutido abre banco em pasta do sistema ({p})"
    return None


def so_staging(unidades):
    return bool(unidades) and all("staging" in u.lower() and not u.lower().startswith("nginx") for u in unidades)


def servico_livre(verbo, args):
    """systemctl/service que não muda serviço compartilhado: leitura, `reload` e unidade só de staging. Verbo ou opção que
    não conheço: pergunta."""
    if verbo == "systemctl":
        pos = posicionais_conhecidos(args, *OPCOES_SYSTEMCTL)
        if pos is None:
            return False
        sub, unidades, pode = (pos[0] if pos else "list-units"), pos[1:], SYSTEMCTL_PODE
    else:  # service <nome> <ação>
        if args in (["--status-all"], ["--version"], ["--help"], ["-h"]):
            return True
        if any(a.startswith("-") for a in args):
            return False
        sub, unidades, pode = (args[1] if len(args) > 1 else "status"), args[:1], {"status", "reload", "configtest"}
    return sub in pode or (sub in ("restart", "stop", "start", "try-restart") and so_staging(unidades))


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


def _sql_sem_texto(t, verbo):
    """O SQL sem texto entre aspas e sem comentário (o `/*! ... */` do MySQL roda: fica). No PostgreSQL a barra só escapa
    dentro de E'...' e `#` é operador; no MySQL `--` só é comentário seguido de espaço."""
    saida, i, n, pg = [], 0, len(t), verbo == "psql"
    while i < n:
        c = t[i]
        if c in "'\"":
            escapa = not pg or (c == "'" and i > 0 and t[i - 1] in "eE" and not (i > 1 and (t[i - 2].isalnum() or t[i - 2] == "_")))
            j = i + 1
            while j < n and not (t[j] == c and t[j + 1:j + 2] != c):
                j += 2 if t[j] == c or (escapa and t[j] == "\\") else 1
            saida.append(" '' ")
            i = j + 1
        elif (t.startswith("--", i) and (pg or not t[i + 2:i + 3].strip())) or (c == "#" and not pg):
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


def motivo_do_texto_sql(texto, atual, conf, verbo):
    """(motivo para perguntar ou None, banco atual depois do texto). None se todo comando do texto só lê ou só grava em
    banco de teste; o `\\c` e o `USE` de um texto valem para o seguinte."""
    if re.search(r"\$\(|`|\$\{|\$[A-Za-z_]", texto):
        return "SQL montado por variável ou por outro comando: não dá para ler antes de rodar", atual
    for st in re.split(r";|\n(?=\s*\\)", _sql_sem_texto(texto, verbo)):
        st = st.strip()
        if not st:
            continue
        if st.startswith("\\"):
            meta, *resto = st[1:].split() or [""]
            if meta in ("c", "connect") and resto:
                atual = nome_do_banco(resto[0])
            elif not PSQL_META_LEITURA.fullmatch(meta):
                return f"`\\{meta}` no cliente do banco roda arquivo, grava arquivo ou abre o shell", atual
            continue
        palavras = st.lower().split()
        kw = palavras[0]
        if RX_SQL_PERIGO.search(st):
            return "SQL que lê ou grava arquivo, carrega plugin ou mexe em processo do servidor", atual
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
                return f"`{kw.upper()} {m.group(1).upper()}` muda o servidor do banco", atual
            if m and m.group(1).lower() in ("database", "schema"):
                alvos = [m.group(2) or ""]
            if verbo != "psql":  # no MySQL, banco.tabela grava em outro banco
                alvos += RX_SQL_QUALIFICADO.findall(st)
            fora = [a for a in alvos if not banco_de_teste(a, conf)]
            if fora:
                return f"SQL que grava no banco `{fora[0] or 'não identificado'}`, que não é de teste", atual
            continue
        return f"`{kw.upper()}` não está na lista de leitura do banco: muda o servidor, a senha, um processo ou roda arquivo", atual
    return None, atual


# Opções dos clientes: (curtas sem valor, curtas com valor, longas sem valor, longas com valor)
OPCOES_SQL = {
    "mysql": ("ABbCcEfGgHiLNnoqrstTUVvwWXI?#", "eDhPSup", set((
        "help version batch silent column-names table raw vertical force html xml verbose wait reconnect auto-rehash "
        "no-auto-rehash one-database local-infile binary-mode comments compress line-numbers ssl ssl-verify-server-cert "
        "disable-ssl-verify-server-cert no-defaults print-defaults safe-updates i-am-a-dummy unbuffered quick no-beep "
        "ignore-spaces named-commands no-named-commands auto-vertical-output binary-as-hex column-type-info "
        "progress-reports show-warnings no-tee no-pager sigint-ignore connect-expired-password password "
        "get-server-public-key debug-info debug-check enable-cleartext-plugin").split()), set((
        "execute database host port socket user init-command tee pager delimiter default-character-set protocol "
        "connect-timeout max-allowed-packet max-join-size net-buffer-length prompt select-limit ssl-ca ssl-cert ssl-key "
        "ssl-mode ssl-capath ssl-cipher ssl-crl tls-version defaults-file defaults-extra-file defaults-group-suffix "
        "login-path character-sets-dir plugin-dir default-auth server-public-key-path").split())),
    "psql": ("abeElnqsSAHtxz01wWXV?", "cdfLoFPRTvhpU", set((
        "list version no-psqlrc single-transaction help echo-all echo-errors echo-queries echo-hidden no-readline quiet "
        "single-step single-line no-align csv html tuples-only expanded field-separator-zero record-separator-zero "
        "no-password password").split()), set((
        "command dbname file field-separator host log-file output port pset record-separator set table-attr username "
        "variable").split())),
}


def nome_do_banco(valor):
    """O banco de um nome, de um `dbname=x host=y` ou de uma URI postgresql://."""
    if "://" in valor:
        try:
            u = urllib.parse.urlsplit(valor)
        except ValueError:
            return ""  # URI que não sei ler: banco não identificado
        return urllib.parse.parse_qs(u.query).get("dbname", [u.path.lstrip("/")])[-1]
    if "=" in valor:
        m = re.search(r"(?:^|\s)dbname\s*=\s*'?([^\s']*)", valor)
        return m.group(1) if m else ""
    return valor


def ler_sql(verbo, args):
    """(SQL das opções na ordem em que roda, banco, arquivos que o cliente grava, motivo de não ter entendido). Opção colada
    ou combinada (`-Ne`, `-tAc`, `-e"..."`) é lida; a que não conheço vira pergunta."""
    pg = verbo == "psql"
    curtas, com_valor, longas, longas_com_valor = OPCOES_SQL["psql" if pg else "mysql"]
    textos, inicial, banco, saidas, duvida, i = [], [], "", [], None, 0

    def estranha(a):
        return f"opção `{a.split('=', 1)[0]}` do `{verbo}` que não conheço: não dá para saber o que ele vai rodar"

    def guardar(nome, valor):
        nonlocal banco, duvida
        if nome in (("c", "command") if pg else ("e", "execute")):
            textos.append(valor)
        elif nome == "init-command" and not pg:
            inicial.append(valor)
        elif nome in (("d", "dbname") if pg else ("D", "database")):
            banco = valor
        elif pg and nome in ("f", "file"):
            textos.append("\\i " + valor)
        elif nome in (("o", "output", "L", "log-file") if pg else ("tee",)):
            saidas.append(valor)
            if valor.startswith("|"):
                duvida = f"`{verbo}` manda o resultado para outro comando"
        elif nome in ("pager", "plugin-dir"):
            duvida = f"`{verbo} --{nome}` roda outro programa"

    while i < len(args):
        a = args[i]
        if a.startswith("--") and len(a) > 2:
            nome, igual, valor = a[2:].partition("=")
            nome = re.sub(r"^loose-", "", nome.replace("_", "-"))
            if nome in longas_com_valor:
                if not igual:
                    i += 1
                    valor = args[i] if i < len(args) else ""
                guardar(nome, valor)
            elif nome not in longas and not (not pg and re.sub(r"^(?:skip|disable|enable)-", "", nome) in longas):
                duvida = duvida or estranha(a)
        elif a.startswith("-") and len(a) > 1:
            for k, c in enumerate(a[1:], 1):
                if c in com_valor:
                    valor = a[k + 1:]
                    if c == "p" and not pg:
                        break  # a senha do MySQL só vem colada
                    if not valor and i + 1 < len(args):
                        i += 1
                        valor = args[i]
                    guardar(c, valor)
                    break
                if c not in curtas:
                    duvida = duvida or estranha(a)
                    break
        else:
            banco = banco or a
        i += 1
    return inicial + textos, nome_do_banco(banco), saidas, duvida


def motivo_sql(verbo, args, simples, conf):
    """Motivo para perguntar de um mysql/mariadb/psql (-e/-c, heredoc, arquivo na entrada ou cano), ou None."""
    textos, banco, _, duvida = ler_sql(verbo, args)
    if duvida:
        return duvida
    if simples["heredoc"] is not None and not textos:
        textos.append(simples["heredoc"])
    if not textos:
        if (simples["cano"] or any(op == "<" for op, _ in simples["redirs"])) and not banco_de_teste(banco, conf):
            return f"SQL de arquivo ou de outro comando vai para o banco `{banco or 'não identificado'}`, que não é de teste"
        return None
    for texto in textos:
        motivo, banco = motivo_do_texto_sql(texto, banco, conf, verbo)
        if motivo:
            return motivo
    return None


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
    flag = valor_de_opcao(args, ("--env",)) or ""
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


ARTISAN_COM_VALOR = ("--env", "--database", "--connection", "--path", "--seeder", "--class", "--step", "--batch")


def motivo_artisan(toks, base, conf, ambiente):
    """Pergunta se `artisan migrate`, `db:*` ou `tinker` vai gravar num banco que não é de teste. Vale `php artisan`,
    `./artisan`, `../outro/artisan` e `php -d x=y ../outro/artisan`: o `.env` lido é o da pasta do arquivo artisan.
    Opção antes do subcomando (`--force migrate`) não o esconde; `--database` de outra conexão pergunta."""
    i = next((k for k, t in enumerate(toks) if t.rsplit("/", 1)[-1] == "artisan"), None)
    if i is None:
        return None
    resto = toks[i + 1:]
    sub = next(iter(posicionais_de(resto, ARTISAN_COM_VALOR)), "")
    if not (sub == "tinker" or sub == "migrate" or sub.startswith(("migrate:", "db:"))) \
            or sub in ("migrate:status", "db:show", "db:table", "db:monitor"):
        return None
    arquivo = resolver(toks[i], base)
    amb_total = {**ambiente, **atribuicoes(toks)}
    alvo = banco_do_artisan(os.path.dirname(str(arquivo)), resto, amb_total) if arquivo else None
    if alvo is None:
        return f"`artisan {sub}` sem `.env` que eu consiga conferir: não sei em que banco ele grava"
    conexao, banco, amb = alvo
    pedida = valor_de_opcao(resto, ("--database",))
    if pedida and pedida != conexao and pedida != "testing" and not banco_de_teste(pedida, conf):
        return f"`artisan {sub} --database={pedida}` usa outra conexão: não sei em que banco ela grava"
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
    if verbo in SAIDA_CONFERIDA:
        return not escritas_no_lugar(verbo, args)
    if verbo in LEITORES:
        return True
    if verbo.rstrip("0123456789.") == "python" and args[:2] == ["-m", "json.tool"]:
        return len(posicionais(args[2:])) <= 1  # o segundo arquivo é a saída
    if verbo == "sed":
        return not any(re.fullmatch(r"-[A-Za-z]*i.*|--in-place.*", a) for a in args) \
            and all(a.startswith("/dev/") for a in arquivos_do_w(args))
    if verbo in ("awk", "gawk", "mawk"):
        programa = next(iter(posicionais_de(args, ("-F", "-v"))), "")
        return not any(a == "-f" or a.startswith(("-i", "--inplace")) for a in args) \
            and not re.search(r"\bprintf?\b[^;}\n]*[>|]|\|\s*getline|system", programa)
    return sudo_so_le([], verbo, args)


def sub_so_le(verbo, args):
    """O subcomando (`apt list`, `docker ps`) está na lista de leitura? Ele é lido pulando só as opções conhecidas do
    programa: valor de opção não passa por subcomando, e opção desconhecida pergunta."""
    permitido = SUDO_LEITURA_SUB[verbo]
    if verbo in ("apt", "apt-get", "apt-cache") and any(re.match(r"-[A-Za-z]*[co]|--(?:config-file|option)", a) for a in args):
        return False  # -c e -o trazem configuração, que roda comando
    if verbo not in ANTES_DO_SUB:
        if not args or args[0] not in permitido:
            return False
        return verbo != "ufw" or all(a in ("verbose", "numbered") for a in args[1:])
    todos = verbo == "mysqladmin"  # aceita vários comandos na mesma linha: `status shutdown`
    pos = posicionais_conhecidos(args, *ANTES_DO_SUB[verbo], so_o_primeiro=not todos)
    return bool(pos) and all(p in permitido for p in pos)


def sudo_so_le(opcoes, verbo, args):
    if not verbo:  # sudo -l, -v, -k: só consulta; sudo -i, -s, -e: abre shell ou editor
        return bool(opcoes) and not any(re.fullmatch(r"-[A-Za-z]*[ise][A-Za-z]*", o) for o in opcoes)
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
    if verbo == "nginx":  # -c e -g trocam a configuração, que carrega módulo
        return all(re.fullmatch(r"-[tTqvV]+", a) for a in args) and any(re.search(r"[tTvV]", a) for a in args)
    if verbo in ("iptables", "ip6tables"):
        return bool(args) and all(re.fullmatch(r"-[LSnv]+|--line-numbers|--list|-t", a) or not a.startswith("-") for a in args)
    if verbo in SUDO_LEITURA_SUB:
        return sub_so_le(verbo, args)
    return False


def deploy_da_producao(programa, base):
    """É o `deploy.sh` da pasta de produção do config (e não outro arquivo com o mesmo nome)?"""
    prod = gp.pasta_prod()
    if programa and not re.search(r"[/\\]", programa):
        programa = shutil.which(programa)
    p = resolver(programa, base) if programa else None
    return bool(prod) and p == prod / "deploy.sh"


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
    if p is None or deploy_da_producao(str(p), None):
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
        if os.path.exists(pasta / "node_modules" / ".bin" / pacote):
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


@functools.lru_cache(maxsize=256)
def git_saida(pasta, *args):
    pasta = pasta or os.getcwd()
    try:
        r = subprocess.run(["git", "--no-optional-locks", "-C", pasta, *args], capture_output=True, text=True, timeout=2)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def motivo_git(args, base, cmd, conf):
    """(decisão, motivo) para commit e push, conforme "commit_sem_ia" e "autor_git" do config."""
    pasta, _, _, _, resto = git_partes(args, base)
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


def pasta_sensivel_tocada(verbo, args, base):
    """A pasta do sistema em que o comando roda ou que ele recebe, ou o arquivo do Claude que ele recebe; None se nenhum.
    O script que o intérprete só executa (`python3 ~/.claude/kit/kit.py`) não conta."""
    sistema = raizes_sistema()
    if base is not None and em_alguma(Path(base), sistema):
        return base
    executados = set()
    if verbo.rstrip("0123456789.") in INTERPRETES:
        codigo = codigo_embutido(verbo, args)
        script = next((k for k, a in enumerate(args) if not a.startswith("-")), None)
        executados = {k for k, a in enumerate(args) if k == script or a == codigo}
    for k, a in enumerate(args):
        valor = a.split("=", 1)[1] if a.startswith("--") and "=" in a else a
        if valor.startswith("-") or "://" in valor:
            continue
        p = resolver(valor, base)
        if p is None:
            continue
        if em_alguma(p, sistema):
            return p
        if k not in executados and ("/" in valor or valor.startswith(("~", ".")) or os.path.exists(p)) and no_claude(p):
            return p
    return None


def verbos_de(texto):
    """Os verbos dos comandos de um texto (para saber o que roda dentro de $(...) e <(...))."""
    saida = []
    for item in lexar(texto):
        if isinstance(item, dict):
            saida.append(comando(palavras_do_comando(item))[2])
    return saida


def sem_curinga(caminho):
    """`/etc/*.bak` num `for` ou no xargs é cada item de dentro da pasta, não a pasta inteira."""
    m = re.search(r"[*?\[]", caminho)
    if not m or "$(" in caminho:
        return caminho
    return (os.path.dirname(caminho[:m.start()]) or ".").rstrip("/") + "/" + ITEM


def nomes_achados(verbo, args):
    """Os caminhos que find, `grep -l` e `ls -d` devolvem, sem rodar; None se o comando não devolve nomes assim."""
    opc = [a for a in args if a.startswith("-")]
    pos = posicionais(args)
    if verbo == "find":
        raizes, i = [], 0
        while i < len(args):
            a = args[i]
            if a in ("-H", "-L", "-P") or a.startswith("-O"):
                i += 1
            elif a == "-D":
                i += 2
            elif a.startswith("-") or a in ("(", ")", "!"):
                break
            else:
                raizes.append(a)
                i += 1
        return [r.rstrip("/") + "/" + ITEM for r in raizes or ["."]]
    if verbo in ("grep", "egrep", "fgrep", "zgrep", "rg"):
        curtas = "".join(o[1:] for o in opc if not o.startswith("--"))
        recursivo = verbo == "rg" or "r" in curtas or "R" in curtas or "--recursive" in opc
        nomes = "l" in curtas or "--files-with-matches" in opc
        if not any(c in curtas for c in "ef"):
            pos = pos[1:]  # o primeiro é o que se procura
        if nomes and (pos or recursivo):
            return [r.rstrip("/") + "/" + ITEM for r in pos or ["."]] if recursivo else pos
        return ["./" + ITEM] if pos else None  # com arquivo e sem -l sai conteúdo; sem arquivo é filtro
    if verbo == "ls" and pos and any(o == "--directory" or re.fullmatch(r"-[A-Za-z]*d[A-Za-z]*", o) for o in opc):
        return pos
    return None


def entradas_do_cano(cadeia):
    """O que o xargs recebe de quem vem antes no cano. Sem como saber (cat, git ls-files...): algo na pasta atual."""
    for s in reversed(cadeia):
        _, _, verbo, args = comando(s["palavras"])
        if verbo == "echo":
            return " ".join(a for a in args if not re.fullmatch(r"-[neE]+", a)).split()
        if verbo == "printf" and args:
            if "%" in args[0] and len(args) > 1:
                return " ".join(args[1:]).split()
            return re.sub(r"\\[nrt0]", " ", args[0]).split()
        nomes = nomes_achados(verbo, args)
        if nomes is not None:
            return nomes
        if verbo not in FILTROS:
            break
    return ["./" + ITEM]


def separar_xargs(toks):
    """(o que vem antes, comando que o xargs roda, marcador do -I, lê de arquivo) ou None se não há xargs."""
    i = next((k for k, t in enumerate(toks) if t.rsplit("/", 1)[-1] == "xargs" and not comando(toks[:k])[2]), None)
    if i is None:
        return None
    j, marca, arquivo = i + 1, None, False
    while j < len(toks) and toks[j].startswith("-") and len(toks[j]) > 1:
        a, j = toks[j], j + 1
        if a == "--":
            break
        if a.startswith("--"):
            nome, igual, valor = a.partition("=")
            arquivo = arquivo or nome == "--arg-file"
            if nome == "--replace":
                marca = valor or "{}"
            elif nome in XARGS_LONGAS and not igual:
                j += 1
            continue
        for k, c in enumerate(a[1:], 1):
            if c in XARGS_COM_VALOR:
                valor = a[k + 1:]
                if not valor and j < len(toks):
                    valor, j = toks[j], j + 1
                arquivo = arquivo or c == "a"
                marca = valor if c == "I" else marca
                break
            if c in "iel":  # valor opcional, sempre colado
                marca = (a[k + 1:] or "{}") if c == "i" else marca
                break
    return toks[:i], toks[j:], marca, arquivo


class Analise:
    """Uma passada pelo comando: gravações achadas, perguntas e negação (git commit)."""

    def __init__(self, conf, livres_do_leitor=None):
        self.conf, self.achadas, self.perguntas, self.nega, self.texto = conf, [], [], None, ""
        self.livres_do_leitor = livres_do_leitor  # só o agente só leitura tem
        self.negado_ao_leitor, self.ok_do_dono = [], False  # ok_do_dono: grava o aprovacoes.md em pasta que não se sabe
        self.ambiente = {}  # export VAR=valor (e VAR=valor sozinho) valem para os comandos seguintes
        self.vars = {}  # nome -> valores possíveis (um, ou um por volta do `for`)
        ATALHOS.clear()

    def rodar(self, cmd, base, nivel=0):
        if nivel > 4 or self.nega:
            return
        if nivel == 0:
            self.texto = cmd  # o commit olha o texto todo (export GIT_AUTHOR_EMAIL=... && git commit)
        if RX_CANO_SHELL.search(cmd):
            self.perguntas.append("baixa um script da internet e roda direto (`curl | sh`)")
        pilha, baixados, cadeia = [], set(), []
        for item in lexar(cmd):
            if item == "(":
                pilha.append((base, dict(self.vars)))
                continue
            if item == ")":
                if pilha:
                    base, self.vars = pilha.pop()
                continue
            if not item["cano"]:
                cadeia = []
            base, lido = self.simples(item, base, nivel, baixados, cadeia)
            cadeia.append(lido)
            if self.nega:
                return

    def isolado(self, cmd, base, nivel, extras=None):
        """Comando que roda em outro shell ($(...), `sh -c`): vê as variáveis, o que ele define não volta."""
        antes = dict(self.vars)
        self.vars.update({k: [v] for k, v in (extras or {}).items()})
        self.rodar(cmd, base, nivel)
        self.vars = antes

    def substituicao(self, texto, valores, base, nivel):
        """As palavras que o $(...) vai devolver, quando dá para saber sem rodar; None se não dá."""
        if nivel > 4 or texto.lstrip().startswith("("):
            return None
        itens = [x for x in lexar(texto) if isinstance(x, dict)]
        if not itens or itens[-1]["cano"]:
            return None
        for item in itens[:-1]:  # só `cd x && ...` antes do último
            toks = self.expandido(item, valores, base, nivel)["palavras"]
            if toks[:1] != ["cd"]:
                return None
            base = novo_cwd(toks, base)
        ultimo = self.expandido(itens[-1], valores, base, nivel)
        if any(destino != "/dev/null" for _, destino in ultimo["redirs"]):
            return None
        _, _, verbo, args = comando(ultimo["palavras"])
        pos = posicionais(args)
        if verbo == "echo":
            return [a for a in args if not re.fullmatch(r"-[neE]+", a)]
        if verbo == "printf" and args:
            if args[0] in ("%s", "%s\\n"):
                return args[1:]
            return args if len(args) == 1 and "%" not in args[0] else None
        if verbo == "pwd":
            return [base] if base else None
        if verbo == "dirname" and pos:
            pasta = os.path.dirname(pos[-1].rstrip("/"))
            return [pasta] if pasta else (None if "$" in pos[-1] else ["."])
        if verbo == "basename" and pos:
            return [os.path.basename(pos[0].rstrip("/"))]
        if verbo in ("realpath", "readlink") and pos:
            p = resolver(pos[-1], base)
            return [str(p)] if p else None
        if verbo == "mktemp":
            pasta = valor_de_opcao(args, ("-p", "--tmpdir"))
            modelo = next((a for a in pos if a != pasta), "")
            if modelo and not pasta and "-t" not in args:
                return [modelo]
            return [os.path.join(pasta or os.environ.get("TMPDIR") or "/tmp", modelo or "tmp.kit")]
        if verbo == "git":
            resto, pasta = list(args), base
            if resto[:1] == ["-C"] and len(resto) > 1:
                pasta, resto = str(resolver(resto[1], base) or ""), resto[2:]
            if resto != ["rev-parse", "--show-toplevel"] or not pasta:
                return None
            raiz = git_saida(pasta, *resto).strip()
            return [raiz] if raiz else None
        nomes = nomes_achados(verbo, args)
        return None if nomes is None else [sem_curinga(n) for n in nomes]

    def expandir(self, palavra, valores, base, nivel):
        """A palavra com as variáveis conhecidas e os $(...) previsíveis trocados; o resto fica como está. Devolve uma
        lista porque um $(...) sozinho pode virar várias palavras."""
        saida, i, n = [], 0, len(palavra)
        while i < n:
            if palavra.startswith("$(", i):
                j = _balanceado(palavra, i + 2)
            elif palavra.startswith("$`", i):
                j = _fim_crase(palavra, i + 2)
            else:
                m = RX_VAR.match(palavra, i)
                nome = m and (m.group(1) or m.group(2))
                saida.append(valores[nome] if nome in valores else palavra[i])
                i = m.end() if nome in valores else i + 1
                continue
            achado = self.substituicao(palavra[i + 2:j - 1], valores, base, nivel + 1)
            if achado is not None and i == 0 and j == n:
                return achado
            saida.append(palavra[i:j] if achado is None else " ".join(achado))
            i = j
        return ["".join(saida).replace(LIT, "$")]

    def expandido(self, s, valores, base, nivel):
        """O comando simples como o bash vai vê-lo (sem as palavras reservadas do início)."""
        palavras = []
        for w in palavras_do_comando(s):
            m = RX_VAR.fullmatch(w)
            novas = self.expandir(w, valores, base, nivel)
            # `$C` no lugar do comando, numa lista de `for` ou com opções dentro: o bash separa nos espaços.
            if m and (m.group(1) or m.group(2)) in valores and novas and not re.search(r"\$\(|`", novas[0]) \
                    and (not comando(palavras)[2] or palavras[:1] == ["for"] or novas[0].startswith("-")):
                novas = novas[0].split()
            palavras += novas
        redirs = [(op, " ".join(self.expandir(a, valores, base, nivel))) for op, a in s["redirs"]]
        texto = None if s["heredoc"] is None else s["heredoc"].replace(LIT, "$")
        return {**s, "palavras": palavras, "redirs": redirs, "heredoc": texto}

    def variantes(self, s, base):
        """Um conjunto de valores por volta do `for` cujas variáveis o comando usa."""
        textos = " ".join(s["palavras"] + [a for _, a in s["redirs"]])
        usadas = [n for n, v in self.vars.items() if len(v) > 1 and re.search(r"\$\{?%s(?!\w)" % n, textos)]
        fixos = {**({"PWD": base} if base else {}), **{n: v[0] for n, v in self.vars.items()}}
        voltas = itertools.product(*[self.vars[n] for n in usadas])
        return [{**fixos, **dict(zip(usadas, volta))} for volta in itertools.islice(voltas, MAX_VARIANTES)]

    def com_xargs(self, lido, brutos, cadeia, valores, base, nivel):
        """[(palavras, palavras sem troca)] que rodam de fato. Sem xargs, o próprio comando."""
        achado = separar_xargs(lido["palavras"])
        if achado is None:
            return [(lido["palavras"], brutos)]
        antes, cmd, marca, arquivo = achado
        if arquivo or any(op == "<" for op, _ in lido["redirs"]):
            entradas = ["./" + ITEM]
        elif lido["heredoc"] is not None:
            entradas = [x for w in lido["heredoc"].split() for x in self.expandir(w, valores, base, nivel)]
        else:
            entradas = entradas_do_cano(cadeia)
        entradas = [sem_curinga(e) for e in entradas]
        b_antes, b_cmd = (separar_xargs(brutos) or (antes, cmd))[:2]
        cmd, b_cmd = cmd or ["echo"], b_cmd or ["echo"]
        if marca and any(marca in t for t in cmd):
            return [(antes + [t.replace(marca, e) for t in cmd], b_antes + [t.replace(marca, e) for t in b_cmd])
                    for e in entradas[:MAX_VARIANTES]]
        return [(antes + cmd + entradas, b_antes + b_cmd + entradas)]

    def simples(self, s, base, nivel, baixados, cadeia):
        """Confere um comando simples; devolve (pasta atual depois dele, o comando como foi lido)."""
        for interno in s["dentro"]:
            self.isolado(interno, base, nivel + 1)
        lidos = []
        for valores in self.variantes(s, base):
            lido = self.expandido(s, valores, base, nivel)
            lidos.append(lido)
            for op, destino in lido["redirs"]:
                if op in (">", ">>", ">|", "&>", "&>>", "<>") or (op == ">&" and not re.fullmatch(r"\d+-?|-", destino)):
                    if destino != "/dev/null":
                        p = alvo(destino, base)
                        self.achadas.append((">", p, False))
                        self.achadas += [(">", q, False) for q in alvos_do_curinga(destino, base)]
                        self.ok_do_dono = self.ok_do_dono or (p is None and os.path.basename(destino) == "aprovacoes.md")
            if lido["palavras"]:
                brutos = [t.replace(LIT, "$") for t in palavras_do_comando(s)]
                for toks, sem_troca in self.com_xargs(lido, brutos, cadeia, valores, base, nivel):
                    self.um(lido, toks, sem_troca, base, nivel, baixados)
        lido = lidos[0]
        if not lido["palavras"]:
            return base, lido
        for volta in lidos:  # `for x in a b; do ln -s ...`: cada volta deixa o seu link
            if volta["palavras"]:
                self.lembrar(volta["palavras"], base)
        return novo_cwd(lido["palavras"], base), lido

    def um(self, s, toks, brutos, base, nivel, baixados):
        interno = gp._texto_de_dentro(toks)
        if interno is not None:
            self.isolado(interno, base, nivel + 1, atribuicoes(toks))
        sudo, opcoes, verbo, args = comando(toks)
        nome = verbo.rstrip("0123456789.")
        if nome in gp.SHELLS and s["heredoc"] is not None and interno is None \
                and not [a for a in args if not a.startswith("-")]:
            self.isolado(s["heredoc"], base, nivel + 1)  # bash <<EOT ... EOT: o corpo é o script
        escritas = escritas_do_comando(verbo, args, base)
        codigo = codigo_do_comando(verbo, args, s)
        escritas += escritas_do_codigo(verbo, codigo, base)
        self.achadas += escritas
        if any(p is None for _, p, _ in escritas) and any(os.path.basename(a) == "aprovacoes.md" for a in args):
            self.ok_do_dono = True
        if self.livres_do_leitor is not None:
            motivo = motivo_git_do_leitor(args, base, self.livres_do_leitor) if verbo == "git" \
                else motivo_do_leitor(verbo, args, base, self.livres_do_leitor)
            if motivo:
                self.negado_ao_leitor.append(motivo)
        embutido = motivo_do_codigo(verbo, codigo, base)
        if embutido:
            self.perguntas.append(embutido)
        programa = toks[len(toks) - len(args) - 1] if verbo else ""
        self.perguntas_do_comando(s, sudo, opcoes, programa, verbo, args, brutos, base, baixados)
        if verbo == "find":  # o que o -exec roda é conferido como comando
            for interno in comandos_do_find(args):
                self.um({**_novo_simples(), "palavras": interno}, interno, interno, base, nivel + 1, baixados)
        if verbo in ("export", ""):
            self.ambiente.update(atribuicoes([t for t in brutos if t != "export"]))
        if verbo in ("curl", "wget"):
            baixados.update(str(p) for v, p, _ in escritas_do_comando(verbo, args, base) if p)

    def lembrar(self, toks, base):
        """O que o comando deixa para os seguintes: variáveis (atribuição, export, for) e links (ln, mv, rm)."""
        _, _, verbo, args = comando(toks)
        definicoes = args if verbo in ("export", "declare", "local", "readonly", "typeset") else []
        if not verbo and all(RX_ATRIBUI.fullmatch(t) for t in toks):
            definicoes = toks
        for t in definicoes:
            m = RX_ATRIBUI.fullmatch(t)
            if m:
                self.vars[m.group(1)] = [m.group(2)]
        if verbo == "for" and args:
            itens = [sem_curinga(a) for a in args[2:]] if args[1:2] == ["in"] else []
            if itens:
                self.vars[args[0]] = itens[:MAX_VARIANTES]
            else:
                self.vars.pop(args[0], None)
        elif verbo in ("read", "unset"):
            for a in args:
                self.vars.pop(a, None)
        elif verbo == "ln":
            self.lembrar_link(args, base)
        elif verbo in ("rm", "unlink", "mv"):
            self.esquecer_link(verbo, args, base)

    @staticmethod
    def caminho_do_link(link, base):
        pai = resolver(os.path.dirname(link.rstrip("/")) or ".", base)
        return None if pai is None else str(pai / os.path.basename(link.rstrip("/")))

    def lembrar_link(self, args, base):
        opc = [a for a in args if a.startswith("-")]
        curtas = "".join(o[1:] for o in opc if not o.startswith("--"))
        pasta = valor_de_opcao(args, ("-t", "--target-directory"))
        pos = [a for a in posicionais(args) if a != pasta]
        if not pos:
            return
        if pasta:
            pares = [(d, os.path.join(pasta, os.path.basename(d.rstrip("/")))) for d in pos]
        elif len(pos) == 1:
            pares = [(pos[0], os.path.basename(pos[0].rstrip("/")))]
        else:
            link = pos[-1]
            existente = resolver(link, base, "n" not in curtas)
            if len(pos) > 2 or (existente and os.path.isdir(existente) and "T" not in curtas):
                pares = [(d, os.path.join(link, os.path.basename(d.rstrip("/")))) for d in pos[:-1]]
            else:
                pares = [(pos[0], link)]
        simbolico = "s" in curtas or "--symbolic" in opc
        for destino, link in pares:
            chave = self.caminho_do_link(link, base)
            if chave is None:
                continue
            # link simbólico relativo conta a partir da pasta do link (com -r e no link comum, da pasta atual)
            p = alvo(destino, os.path.dirname(chave) if simbolico and "r" not in curtas else base)
            if p is not None and str(p) != chave:
                ATALHOS[chave] = str(p)

    def esquecer_link(self, verbo, args, base):
        pos = posicionais(args)
        for a in (pos[:-1] if verbo == "mv" else pos):
            chave = None if a.endswith("/") else self.caminho_do_link(a, base)
            if chave in ATALHOS:
                destino = ATALHOS.pop(chave)
                if verbo == "mv" and len(pos) == 2:
                    novo = self.caminho_do_link(pos[1], base)
                    if novo:
                        ATALHOS[novo] = destino

    def perguntas_do_comando(self, s, sudo, opcoes, programa, verbo, args, brutos, base, baixados):
        perguntas, conf = self.perguntas, self.conf
        nome = verbo.rstrip("0123456789.")
        if verbo in CLIENTES_SQL:  # com ou sem sudo, o SQL decide: só leitura ou só banco de teste passa
            # SQL e banco são lidos sem a troca das variáveis: `-e "$Q"` continua perguntando
            _, _, verbo_bruto, args_brutos = comando(brutos)
            sql = motivo_sql(verbo, args_brutos if verbo_bruto == verbo else args, s, conf)
            if sql:
                perguntas.append(sql)
        elif os.path.normpath(programa).startswith(os.path.normpath("/etc/init.d") + os.sep):
            if not servico_livre("service", [verbo, *args]):
                perguntas.append(f"`{programa}` muda um serviço da máquina")
        elif sudo and verbo == "deploy.sh":
            antes = s["palavras"][:max(0, len(s["palavras"]) - len(args) - 1)]
            troca_ambiente = any(RX_ATRIBUI.fullmatch(t) for t in antes) \
                or any(re.fullmatch(r"-[A-Za-z]*[Eis][A-Za-z]*|--preserve-env.*|--login|--shell", o) for o in opcoes)
            if troca_ambiente or not deploy_da_producao(programa, base):
                perguntas.append("`sudo deploy.sh` só passa direto com o `deploy.sh` da pasta de produção, sem variável nem `-E`")
        elif sudo and not sudo_so_le(opcoes, verbo, args):
            perguntas.append(f"`sudo {verbo or ' '.join(opcoes)}` não está na lista de leitura: como administrador, nada mais confere o comando")
        elif not sudo and verbo in ("systemctl", "service") and not servico_livre(verbo, args):
            perguntas.append(f"`{verbo} {' '.join(posicionais(args)[:2])}` muda um serviço da máquina")
        elif not sudo and verbo == "mysqladmin" and not sudo_so_le([], verbo, args):
            perguntas.append("`mysqladmin` fora da lista de leitura muda o servidor do banco")
        agenda = motivo_agenda(verbo, args)
        if agenda:
            perguntas.append(agenda)
        if verbo not in TRATADOS | SAIDA_CONFERIDA and not e_leitura(verbo, args):
            p = pasta_sensivel_tocada(verbo, args, base)
            if p:
                perguntas.append(f"`{verbo}` não está na lista de leitura e roda sobre pasta do sistema ou do Claude ({p})")
        instala = motivo_instalacao(verbo, args, base)
        if instala:
            perguntas.append(instala + ". Registre no changelog de infra: o quê, versão, por quê e como tirar")
        escrito = any(t.rsplit("/", 1)[-1] == "artisan" for t in brutos)  # `A="php artisan"; $A migrate`: só no lido
        banco = motivo_artisan(brutos if escrito else s["palavras"], base, conf, self.ambiente)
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
        if p == casa or p.parent == casa or len(p.parts) <= 3 or os.path.exists(p / ".git"):
            return f"`rm -r` apaga uma pasta inteira de trabalho ({p})"
    return None


MSG_APROVACOES = ("docs/aprovacoes.md é o ok do dono: o agente não grava, move nem apaga pelo shell. Peça o ok pelo botão "
                  "(pergunta 'Ok: <ação>', opção Aprovar): o hook do kit grava a linha.")


def decidir(dados):
    """("deny" | "ask" | None, motivo)."""
    nome, ti = dados.get("tool_name"), dados.get("tool_input") or {}
    cwd = os.path.abspath(os.path.expanduser(dados.get("cwd") or os.getcwd()))
    livres = areas_temporarias(dados)
    agente = dados.get("agent_type")
    leitor = agente in SO_LEITURA
    # o relatório do qa e do revisor-seg vai em ~/docs; cópia, banco de teste, perfil e foto, na área de teste. Para o
    # agente só leitura o ~/.claude/state não é livre (é prova do fiscal), e em ~/docs ele não apaga
    estado, docs = (Path.home() / ".claude" / "state").resolve(), (Path.home() / "docs").resolve()
    apagam = [a for a in livres if a != estado] + area_de_teste()
    relatorios = apagam + [docs]
    if nome in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        p = resolver(ti.get("file_path") or ti.get("notebook_path") or "", cwd)
        if leitor and (p is None or not em_alguma(p, relatorios) or e_aprovacoes(p)):
            return "deny", (f"o agente `{agente}` é só leitura e não edita {p or 'arquivo'}. Devolva ao gerente o que precisa "
                            "mudar; relatório, só em ~/docs; arquivo de apoio, só na área de teste (`kit area criar`).")
        motivo = motivo_de_caminho(p, nome, False, livres, None) if p else None
        return ("ask", motivo) if motivo else (None, "")
    if nome != "Bash" or not isinstance(ti.get("command"), str) or not ti["command"].strip():
        return None, ""
    cmd, conf = ti["command"], config()
    analise = Analise(conf, relatorios if leitor else None)
    analise.rodar(cmd, cwd)
    achadas, perguntas = analise.achadas, analise.perguntas
    if leitor:
        fim = ". Devolva ao gerente o que precisa mudar; arquivo de apoio, só na área de teste (`kit area criar`)."
        for verbo, p, _ in achadas:
            if verbo.startswith("git "):
                continue  # o git é julgado pelo subcomando (`motivo_git_do_leitor`)
            if p is not None and not em_alguma(p, apagam if verbo in APAGA else relatorios):
                return "deny", f"o agente `{agente}` é só leitura e este comando grava (`{verbo}` em {p}){fim}"
        if analise.negado_ao_leitor:
            return "deny", f"o agente `{agente}` é só leitura: {analise.negado_ao_leitor[0]}{fim}"
    if analise.ok_do_dono or any(p is not None and e_aprovacoes(p) for _, p, _ in achadas):
        return "deny", MSG_APROVACOES
    if analise.nega:
        return "deny", analise.nega
    prod = gp.pasta_prod()
    for verbo, p, rec in achadas:
        motivo = motivo_de_caminho(p, verbo, rec, livres, prod) if p else None
        if motivo:
            perguntas.append(motivo)
    unicas = list(dict.fromkeys(perguntas))
    return ("ask", "; ".join(unicas[:3])) if unicas else (None, "")


def responder(decisao, motivo):
    fim = "" if decisao == "deny" else ". Com o ok do dono, pode seguir."
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decisao,
                                             "permissionDecisionReason": "guarda-sistema: " + motivo + fim}},
                     ensure_ascii=False), flush=True)


def vigiar(agente, trava):
    """Comando grande demais: responde antes de o Claude Code desistir do hook (o que deixaria o comando rodar)."""
    try:
        prazo = float(os.environ.get("KIT_GUARDA_PRAZO") or PRAZO_S)
    except ValueError:
        prazo = PRAZO_S

    def estourou():
        with trava:
            responder("deny" if agente in SO_LEITURA else "ask",
                      "comando grande demais para conferir dentro do tempo: divida em partes menores")
            os._exit(0)

    relogio = threading.Timer(max(0.0, prazo - (time.monotonic() - INICIO)), estourou)
    relogio.daemon = True
    relogio.start()
    return relogio


def main():
    try:
        dados = json.load(sys.stdin)
    except Exception:
        return
    if not isinstance(dados, dict):
        return
    trava = threading.Lock()
    relogio = vigiar(dados.get("agent_type"), trava)
    try:
        decisao, motivo = decidir(dados)
    except Exception as e:  # calar aqui deixaria o comando rodar sem ninguém conferir
        decisao, motivo = "ask", f"não consegui conferir este comando ({type(e).__name__}); confira antes de liberar"
    with trava:
        relogio.cancel()
        if decisao:
            responder(decisao, motivo)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
