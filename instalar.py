#!/usr/bin/env python3
"""Instalador do kit (Python 3.8+, so biblioteca padrao; Linux e Windows).

  python3 instalar.py              simula: mostra o que criaria, substituiria e acrescentaria nos hooks. Nada muda.
  python3 instalar.py --aplicar    instala de verdade (backup primeiro).
  python3 instalar.py --voltar     simula o desfazer da ultima instalacao (mostra o diff do settings.json e dos hooks;
                                   ou --voltar <pasta>: so vale pasta backups/kit-AAAAMMDD-HHMMSS dentro do destino).
  python3 instalar.py --voltar --aplicar   desfaz de verdade (nada e apagado: o que o kit criou vai para backups/.../novos/).
No Windows use `py` no lugar de `python3`.

O que faz com --aplicar, nesta ordem:
  1. le o MANIFESTO.txt (lista fechada) e confere tudo; settings.json invalido ou hook quebrado: para sem mexer em nada;
  2. testa cada hook com entrada vazia (precisa sair com codigo 0 em ate 2 s);
  3. guarda o hash de rules/, local/ e memory/ (camada local da maquina);
  4. backup em <destino>/backups/kit-AAAAMMDD-HHMMSS/ (arquivos substituidos, settings.json e manifesto.json);
  5. copia os arquivos do manifesto e so ACRESCENTA ao settings.json os hooks do kit que faltam
     (reconhecidos pelo nome do script) e as negacoes de leitura de .env e ~/.ssh (permissions.deny);
     nunca apaga hook ou regra alheia nem mexe em outra chave; a única retirada é a das peças que o próprio kit
     aposentou (APOSENTADOS e HOOKS_APOSENTADOS), que vão para o backup e voltam com --voltar;
  6. grava kit-versao, kit/canal, kit/origem e kit/clone;
  7. confere o hash de rules/, local/ e memory/: mudou, desfaz tudo e para.
Duas execucoes ao mesmo tempo: a segunda para (arquivo de trava no destino; trava com mais de 10 min e esquecida).
Nunca escreve em rules/, local/, memory/, projects/ nem em credenciais. Quem escreve o perfil e o kit/perfil.py."""
import argparse
import difflib
import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path, PurePosixPath, PureWindowsPath

# (evento, matcher, script sem .py, timeout em segundos)
HOOKS = [
    ("UserPromptSubmit", None, "comando-ditado", 5),
    ("UserPromptSubmit", None, "projeto-citado", 5),
    ("PreToolUse", "Bash|PowerShell", "aviso-risco", 5),
    ("PreToolUse", "Bash", "guarda-fluxo", 5),
    ("PreToolUse", "Bash", "guarda-producao", 5),
    ("PreToolUse", "Bash", "guarda-sistema", 5),
    ("PreToolUse", "Edit|Write|MultiEdit", "guarda-docs", 5),
    ("PreToolUse", "Edit|Write|MultiEdit|NotebookEdit", "guarda-producao", 5),
    ("PreToolUse", "Edit|Write|MultiEdit|NotebookEdit", "guarda-sistema", 5),
    ("PreToolUse", "AskUserQuestion", "botao-ok", 5),
    ("PostToolUse", "AskUserQuestion", "botao-ok", 5),
    ("PostToolUse", "Edit|Write|MultiEdit|NotebookEdit|Bash|PowerShell", "registro", 5),
    ("StopFailure", None, "registro", 5),
    ("SessionEnd", None, "registro", 5),
    ("Stop", None, "situacao-em-dia", 10),
    ("Stop", None, "estado_em_dia", 10),
    ("SessionStart", "compact|clear", "reinjetar_estado", 5),
    ("SessionStart", "startup", "kit_versao_aviso", 5),
    ("SessionStart", None, "decisoes-pendentes", 5),
]

# Peças que o kit deixou de usar: --aplicar tira do lugar e guarda em backups/kit-.../arquivos/ (--voltar devolve).
APOSENTADOS = ("kit/kit_rota.py", "kit/kit_contador.py", "hooks/aviso_contexto.py", "hooks/freio-pausa.py",
               "commands/kit-enviar.md")
# Hooks aposentados: o registro deles sai do settings.json junto, senão o comando apontaria para arquivo que não existe.
HOOKS_APOSENTADOS = ("aviso_contexto", "freio-pausa")
# Compactação depois de pausa longa: hoje é do próprio Claude Code; o dono põe a variável (o instalador não grava env).
VAR_COMPACTACAO = "CLAUDE_CODE_IDLE_COMPACT_MIN_TOKENS"

# Pastas e arquivos que o manifesto nunca pode citar como destino (camada local, dados e credenciais).
PROIBIDOS = ("local", "rules", "memory", "projects", "backups", "settings.json", "settings.local.json",
             ".credentials.json", "credentials.json", ".env")
PASTAS_DO_DONO = ("rules", "local", "memory")
NOME_TRAVA = ".kit-instalando.lock"
TRAVA_VALIDADE_S = 600
MARCA_KIT = "<!-- claude-kit"  # primeira linha do CLAUDE.md que o kit instala
# Negacoes que o kit ACRESCENTA em permissions.deny (nunca remove regra do dono). .env de exemplo continua legivel.
# Sintaxe conferida na documentacao de permissoes do Claude Code (gitignore; "//" = raiz do disco, "~/" = home):
# "**/.env" so vale a partir da pasta onde a sessao comecou; "//**/.env" vale em qualquer lugar do disco.
# Lista explicita de sufixos (e nao ".env.*"): deny vence allow e a regra "!" so vale a partir da pasta da sessao,
# entao um curinga negaria tambem o .env.example. Sufixo fora da lista segue legivel: o dono acrescenta o dele.
_SUFIXOS_ENV = ("local", "production", "development", "staging", "test", "prod", "dev", "stage", "homolog",
                "bak", "backup", "old", "ci", "live")
NEGACOES_LEITURA = (("Read(//**/.env)",)
                    + tuple(f"Read(//**/.env.{s})" for s in _SUFIXOS_ENV)
                    + ("Read(//**/.env.*.local)", "Read(~/.ssh/**)"))
LIMITE_SMOKE_S = 2
SMOKE_VARIAVEIS_LIMPAS = ("CLAUDE_CONFIG_DIR", "KIT_CONFIG", "KIT_VERSAO_URL", "KIT_VERSAO_CACHE_H", "KIT_AVISO_VERSAO",
                          "FREIO_PAUSA_MIN", "FREIO_CTX_MIN", "KIT_ROTA_LOG")
RX_REGRAS_MAQUINA = re.compile(r"^##\s+Regras desta m[aá]quina\s*$", re.I | re.M)
RX_CANAL = re.compile(r"[A-Za-z0-9._-]{1,40}")
RX_ORIGEM = re.compile(r"[A-Za-z0-9_.-]{1,60}/[A-Za-z0-9_.-]{1,100}")
RX_VERSAO = re.compile(r"[0-9A-Za-z.+-]{1,30}")


class ErroInstalacao(Exception):
    """Erro previsto: a mensagem vai para o dono e nada foi (ou ficou) alterado."""


def dizer(texto=""):
    print(texto)


def sistema_atual():
    return "Windows" if os.name == "nt" else platform.system() or "Linux"


# ---------- manifesto ----------

def _destino_valido(destino):
    d = destino.replace("\\", "/")
    if not d or d.startswith("/") or re.match(r"^[A-Za-z]:", d) or "\x00" in d:
        raise ErroInstalacao(f"MANIFESTO: destino inválido: {destino}")
    partes = [p for p in d.split("/") if p not in ("", ".")]
    if not partes or ".." in partes:
        raise ErroInstalacao(f"MANIFESTO: destino inválido: {destino}")
    # Windows tira ponto e espaco do fim do nome (x.md. vira x.md) e ':' abre fluxo alternativo (x.md:fluxo).
    if any(p != p.rstrip(". ") or ":" in p for p in partes):
        raise ErroInstalacao(f"MANIFESTO: nome com ponto/espaço no fim ou ':' não é permitido: {destino}")
    if partes[0].lower() in PROIBIDOS or partes[-1].lower() in PROIBIDOS:
        raise ErroInstalacao(f"MANIFESTO: destino não permitido (camada local ou dado da máquina): {destino}")
    return "/".join(partes)


def ler_manifesto(texto):
    """Lista de (origem, destino). Linha: 'origem destino'. # comenta."""
    pares, vistos = [], set()
    for n, bruta in enumerate(str(texto).splitlines(), 1):
        linha = bruta.split("#", 1)[0].strip() if bruta.lstrip().startswith("#") else bruta.strip()
        if not linha:
            continue
        cols = linha.split()
        if len(cols) != 2:
            raise ErroInstalacao(f"MANIFESTO linha {n}: use 'origem destino' (achei {len(cols)} colunas)")
        origem, destino = cols
        o = origem.replace("\\", "/")
        if o.startswith("/") or re.match(r"^[A-Za-z]:", o) or ".." in o.split("/") or "\x00" in o:
            raise ErroInstalacao(f"MANIFESTO linha {n}: origem fora do repositório: {origem}")
        destino = _destino_valido(destino)
        if destino in vistos:
            raise ErroInstalacao(f"MANIFESTO linha {n}: destino repetido: {destino}")
        vistos.add(destino)
        pares.append((o, destino))
    if not pares:
        raise ErroInstalacao("MANIFESTO vazio")
    return pares


# ---------- hooks no settings.json ----------

def comando_hook(python, caminho, sistema):
    """Comando gravado no settings.json: interpretador direto + caminho absoluto, sem shell Unix.
    Aspas SEMPRE (nao so com espaco): caminho com espaco, '&' ou ';' nao vira outro comando.
    Windows: barras normais e aspas duplas. Linux/macOS: aspas simples."""
    if sistema == "Windows":
        py = PureWindowsPath(python).as_posix()
        cam = PureWindowsPath(caminho).as_posix()
        return f'"{py}" -X utf8 "{cam}"'
    py = PurePosixPath(python).as_posix() if os.sep == "\\" else str(python)
    q = (lambda s: "'" + s.replace("'", "'\"'\"'") + "'")
    return f"{q(py)} -X utf8 {q(str(caminho))}"


def _rx_script(script):
    return re.compile(r"(?:^|[\s\"'/\\])" + re.escape(script) + r"\.py(?=$|[\s\"'])")


def _conferir_forma(settings):
    if not isinstance(settings, dict):
        raise ErroInstalacao("settings.json inválido: o conteúdo não é um objeto JSON")
    perm = settings.get("permissions", {})
    if not isinstance(perm, dict):
        raise ErroInstalacao("settings.json inválido: 'permissions' não é um objeto")
    if not isinstance(perm.get("deny", []), list):
        raise ErroInstalacao("settings.json inválido: permissions.deny não é uma lista")
    hooks = settings.get("hooks", {})
    if not isinstance(hooks, dict):
        raise ErroInstalacao("settings.json inválido: 'hooks' não é um objeto")
    for evento, grupos in hooks.items():
        if not isinstance(grupos, list):
            raise ErroInstalacao(f"settings.json inválido: hooks.{evento} não é uma lista")
        for g in grupos:
            if not isinstance(g, dict) or not isinstance(g.get("hooks", []), list):
                raise ErroInstalacao(f"settings.json inválido: hooks.{evento} tem um grupo fora do formato")
            for h in g.get("hooks", []):
                if not isinstance(h, dict):
                    raise ErroInstalacao(f"settings.json inválido: hooks.{evento} tem um hook fora do formato")


def _fichas(matcher):
    return [x for x in (matcher or "").split("|") if x]


def matchers_cobertos(settings, evento, script):
    """Fichas de matcher (Bash, Edit...) que ja chamam o script neste evento.
    '*' marca matcher vazio/curinga (cobre qualquer ferramenta). Matcher ausente nao e o mesmo que curinga
    para evento com ferramenta, mas para quem chama tem o mesmo efeito: cobre tudo."""
    rx = _rx_script(script)
    cobertos = set()
    for g in settings.get("hooks", {}).get(evento, []):
        if not any(rx.search(str(h.get("command", ""))) for h in g.get("hooks", [])):
            continue
        m = g.get("matcher")
        if m in (None, "", "*", ".*"):
            cobertos.add("*")
        else:
            cobertos.update(_fichas(m))
    return cobertos


def tem_hook(settings, evento, matcher, script):
    cobertos = matchers_cobertos(settings, evento, script)
    if matcher is None:
        return "*" in cobertos
    return "*" in cobertos or all(f in cobertos for f in _fichas(matcher))


def acrescentar_hooks(settings, comando_de, tabela=None):
    """(novo_settings, [(evento, matcher, script) acrescentados]). Nao altera o recebido; so acrescenta.
    Hook ja existente com parte das ferramentas (ex.: so Bash): acrescenta so o que falta (PowerShell)."""
    tabela = HOOKS if tabela is None else tabela
    _conferir_forma(settings)
    novo = json.loads(json.dumps(settings))
    adicionados = []
    for evento, matcher, script, timeout in tabela:
        if matcher is None:
            if tem_hook(novo, evento, None, script):
                continue
            falta = None
        else:
            cobertos = matchers_cobertos(novo, evento, script)
            if "*" in cobertos:
                continue
            faltando = [f for f in _fichas(matcher) if f not in cobertos]
            if not faltando:
                continue
            falta = "|".join(faltando)
        grupo = {"hooks": [{"type": "command", "command": comando_de(script), "timeout": timeout}]}
        if falta is not None:
            grupo = {"matcher": falta, **grupo}
        novo.setdefault("hooks", {}).setdefault(evento, []).append(grupo)
        adicionados.append((evento, falta, script))
    return novo, adicionados


def acrescentar_negacoes(settings):
    """(novo_settings, [regras acrescentadas]). So acrescenta em permissions.deny o que falta; nao altera o recebido."""
    _conferir_forma(settings)
    atuais = settings.get("permissions", {}).get("deny", [])
    faltam = [r for r in NEGACOES_LEITURA if r not in atuais]
    if not faltam:
        return settings, []
    novo = json.loads(json.dumps(settings))
    novo.setdefault("permissions", {}).setdefault("deny", []).extend(faltam)
    return novo, faltam


def retirar_hooks(settings, destino, scripts=None):
    """(novo_settings, [(evento, script)] retirados). Só sai o comando que chama o script aposentado na pasta de
    hooks do kit (~/.claude/hooks ou <destino>/hooks) e nenhum outro script; comando composto com algo do dono fica."""
    scripts = HOOKS_APOSENTADOS if scripts is None else scripts
    _conferir_forma(settings)
    pastas = r"(?:\.claude|" + re.escape(Path(destino).as_posix()) + r")[/\\]+hooks[/\\]+"
    novo = json.loads(json.dumps(settings))
    retirados = []
    for evento in list(novo.get("hooks", {})):
        grupos, mudou = [], False
        for g in novo["hooks"][evento]:
            ficam = []
            for h in g.get("hooks", []):
                cmd = str(h.get("command", ""))
                chamados = {re.split(r"[/\\]", x)[-1] for x in re.findall(r"[^\s\"';&|()]+\.(?:py|sh)\b", cmd)}
                alvo = next((s for s in scripts if chamados == {s + ".py"}
                             and re.search(pastas + re.escape(s) + r"\.py(?=$|[\s\"';&|)])", cmd)), None)
                if alvo is None:
                    ficam.append(h)
                else:
                    retirados.append((evento, alvo))
                    mudou = True
            if ficam or not g.get("hooks"):
                grupos.append({**g, "hooks": ficam} if "hooks" in g else g)
        if mudou and not grupos:
            del novo["hooks"][evento]
        else:
            novo["hooks"][evento] = grupos
    return (novo, retirados) if retirados else (settings, [])


def passo_da_compactacao(settings, destino):
    """Lembrete do passo manual enquanto a variável não estiver no settings.json."""
    env = settings.get("env")
    if isinstance(env, dict) and env.get(VAR_COMPACTACAO):
        return
    dizer(f"Passo manual (o instalador não faz): para compactar sozinho depois de pausa longa, ponha em "
          f"{Path(destino) / 'settings.json'}, dentro de \"env\": \"{VAR_COMPACTACAO}\": \"100000\" "
          "(Claude Code 2.1.290 ou mais novo; detalhes no settings.md do kit).")


def _comandos(settings):
    return [str(h.get("command", "")) for gs in settings.get("hooks", {}).values() for g in gs for h in g.get("hooks", [])]


def aposentados_presentes(destino, settings_novo, lista=None):
    """([rel a aposentar], [avisos]). Não mexe em link nem em arquivo que algum comando do settings ainda chama."""
    destino = Path(destino)
    lista = APOSENTADOS if lista is None else lista
    comandos = _comandos(settings_novo)
    try:  # settings.local.json: só leitura, para não deixar um hook do dono apontando para o nada
        local = json.loads((destino / "settings.local.json").read_text(encoding="utf-8-sig"))
        _conferir_forma(local)
        comandos += _comandos(local)
    except (OSError, ValueError, ErroInstalacao):
        pass
    saem, avisos = [], []
    for rel in lista:
        alvo = destino / rel
        if alvo.is_symlink() or _pai_que_e_link(alvo, rel) is not None:
            avisos.append(f"{rel}: é link (ou está em pasta que é link); deixei como está.")
        elif alvo.is_file():
            if any(_rx_nome(Path(rel).name).search(c) for c in comandos):
                avisos.append(f"{rel}: um comando do settings ainda chama esse arquivo; deixei como está "
                              "(tire a linha e rode de novo).")
            else:
                saem.append(rel)
    return saem, avisos


def _rx_nome(nome):
    return re.compile(r"(?:^|[\s\"'/\\])" + re.escape(nome) + r"(?=$|[\s\"';&|)])")


# ---------- arquivos ----------

def hash_arvore(pasta):
    """Hash de nomes e conteudo de uma pasta (sem seguir links). Pasta inexistente: valor fixo."""
    pasta = Path(pasta)
    h = hashlib.sha256()
    if not pasta.is_dir():
        return "inexistente"
    for raiz, dirs, arqs in os.walk(pasta):
        dirs.sort()
        for nome in sorted(dirs) + sorted(arqs):
            p = Path(raiz) / nome
            rel = p.relative_to(pasta).as_posix()
            if p.is_symlink():
                h.update(("L:" + rel + "->" + os.readlink(p)).encode("utf-8", "replace"))
            elif p.is_dir():
                h.update(("D:" + rel).encode("utf-8", "replace"))
            else:
                h.update(("F:" + rel).encode("utf-8", "replace"))
                try:
                    h.update(p.read_bytes())
                except OSError:
                    h.update(b"?")
    return h.hexdigest()


def _sha(dados):
    return hashlib.sha256(dados).hexdigest()


def _marcas(destino):
    """Hash das pastas do dono (rules/, local/, memory/): o instalador nao escreve ali, antes e depois tem de ser igual."""
    return tuple(hash_arvore(Path(destino) / p) for p in PASTAS_DO_DONO)


def _pai_que_e_link(alvo, rel):
    """Pasta entre o destino e o arquivo (agents/, hooks/...) que seja link simbolico, ou None.
    O proprio destino pode ser link (ex.: dotfiles); so as pastas de DENTRO dele nao."""
    n = len(Path(rel).parts)
    for pai in list(Path(alvo).parents)[:max(n - 1, 0)]:
        if pai.is_symlink():
            return pai
    return None


def _modo(caminho):
    try:
        return Path(caminho).stat().st_mode & 0o777
    except OSError:
        return None


@contextmanager
def _trava(destino):
    """Trava simples contra duas execucoes com --aplicar ao mesmo tempo (arquivo criado de forma exclusiva)."""
    destino = Path(destino)
    destino.mkdir(parents=True, exist_ok=True)
    caminho = destino / NOME_TRAVA
    criada = False
    for _ in range(2):
        try:
            fd = os.open(str(caminho), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            try:
                idade = time.time() - caminho.lstat().st_mtime
            except OSError:
                continue  # sumiu entre a tentativa e a leitura: tenta de novo
            if idade > TRAVA_VALIDADE_S:
                try:
                    caminho.unlink()
                except OSError:
                    pass
                continue
            raise ErroInstalacao(f"outra instalação ou volta parece estar em andamento ({caminho}). Espere terminar; "
                                 "se tem certeza de que não há outra, apague esse arquivo e rode de novo.")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(f"{os.getpid()}\n")
        criada = True
        break
    if not criada:
        raise ErroInstalacao(f"não consegui criar a trava {caminho}; tente de novo")
    try:
        yield
    finally:
        try:
            caminho.unlink()
        except OSError:
            pass


def _escrever(caminho, dados, modo=None):
    """Escrita atomica (arquivo temporario ao lado + os.replace)."""
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + caminho.name + ".", suffix=".tmp", dir=str(caminho.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(dados)
        if modo is not None:
            try:
                os.chmod(tmp, modo)
            except OSError:
                pass
        os.replace(tmp, caminho)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _mover(origem, destino):
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    if destino.exists():
        destino = destino.with_name(destino.name + "." + datetime.now().strftime("%H%M%S%f"))
    shutil.move(str(origem), str(destino))


def _ler_bytes(caminho):
    try:
        return Path(caminho).read_bytes()
    except OSError:
        return None


def _git(repo, *args):
    try:
        p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, timeout=3,
                           stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace")
        return p.stdout.strip() if p.returncode == 0 else None
    except Exception:
        return None


def descobrir_canal(repo, destino, pedido):
    if pedido:
        c = pedido
    else:
        ramo = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
        c = ramo if ramo and ramo != "HEAD" else None
        if not c:
            antigo = _ler_bytes(Path(destino) / "kit" / "canal")
            c = antigo.decode("utf-8", "replace").strip() if antigo else None
        c = c or "main"
    if not RX_CANAL.fullmatch(c):
        raise ErroInstalacao(f"canal inválido: {c!r} (use letras, números, ponto, hífen)")
    return c


def descobrir_origem(repo, pedido):
    if pedido:
        o = pedido
    else:
        url = _git(repo, "remote", "get-url", "origin") or ""
        m = re.search(r"github\.com[:/]([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$", url)
        o = m.group(1) if m else None
    if o is not None and not RX_ORIGEM.fullmatch(o):
        raise ErroInstalacao(f"origem inválida: {o!r} (use dono/repositório)")
    return o


# ---------- plano ----------

# O guia de design o dono preenche no ~/.claude: a marca guarda o que o kit instalou, para não apagar o que ele escreveu
GUIA_DESIGN = "skills/frontend/guia-design.md"
MARCA_GUIA = "kit/guia-design.sha256"


class Item:
    def __init__(self, rel, dados, alvo):
        self.rel, self.dados, self.alvo = rel, dados, Path(alvo)
        atual = None
        if self.alvo.is_symlink():
            raise ErroInstalacao(f"{rel}: é um link simbólico; não escrevo através de link. Troque por arquivo e rode de novo.")
        pai = _pai_que_e_link(self.alvo, rel)  # escrever nela sai do ~/.claude
        if pai is not None:
            raise ErroInstalacao(f"{rel}: a pasta '{pai.name}' é um link simbólico; não escrevo através de link. "
                                 "Troque por pasta e rode de novo.")
        if self.alvo.is_dir():
            raise ErroInstalacao(f"{rel}: já existe uma pasta com esse nome")
        if self.alvo.exists():
            atual = _ler_bytes(self.alvo)
            if atual is None:
                raise ErroInstalacao(f"{rel}: não consegui ler o arquivo atual")
        self.atual = atual
        self.motivo = ""
        if atual is None:
            self.estado = "novo"
        elif atual == dados:
            self.estado = "igual"
        else:
            self.estado = "diferente"
        if self.rel == "CLAUDE.md" and self.estado == "diferente":
            texto_atual = atual.decode("utf-8", "replace")
            if RX_REGRAS_MAQUINA.search(texto_atual):
                self.estado = "bloqueado"
                self.motivo = ("o CLAUDE.md daqui tem a seção 'Regras desta máquina'; não substituí. "
                               "Levar essas regras para rules/maquina.md é um passo manual, com backup e ok do dono "
                               "(combine com quem cuida do kit); depois rode o instalador de novo.")
            elif not texto_atual.lstrip("\ufeff \t\r\n").startswith(MARCA_KIT):
                self.estado = "bloqueado"
                self.motivo = ("o CLAUDE.md daqui não é o do kit (não tem a marca na primeira linha); não substituí. "
                               "Para adotar o do kit: renomeie o seu (ex.: CLAUDE.md.meu), leve o que vale para "
                               "rules/ (a camada local, que o kit nunca toca) e rode o instalador de novo.")

    @property
    def muda(self):
        return self.estado in ("novo", "diferente")


def montar_plano(repo, destino, manifesto, versao, canal, origem, clone):
    itens = []
    for o, d in manifesto:
        fonte = Path(repo) / o
        if fonte.is_symlink() or not fonte.is_file():
            raise ErroInstalacao(f"MANIFESTO cita arquivo que não existe no repositório: {o}")
        itens.append(Item(d, fonte.read_bytes(), Path(destino) / d))
    extras = [("kit-versao", versao + "\n"), ("kit/canal", canal + "\n"), ("kit/clone", clone + "\n")]
    for i in itens:
        if i.rel != GUIA_DESIGN:
            continue
        marca = _ler_bytes(Path(destino) / MARCA_GUIA) if (Path(destino) / MARCA_GUIA).is_file() else b""
        if i.estado == "diferente" and hashlib.sha256(i.atual).hexdigest() != (marca or b"").decode("ascii", "replace").strip():
            i.estado = "bloqueado"
            i.motivo = (f"o guia de design daqui foi preenchido ou mudado; não substituí. O do kit novo está em "
                        f"{Path(repo) / GUIA_DESIGN}: leve o que interessar para o seu.")
        else:
            extras.append((MARCA_GUIA, hashlib.sha256(i.dados).hexdigest() + "\n"))
    if origem:
        extras.append(("kit/origem", origem + "\n"))
    for rel, texto in extras:
        itens.append(Item(rel, texto.encode("utf-8"), Path(destino) / rel))
    return itens


def _diff_curto(item, linhas=8):
    try:
        a = item.atual.decode("utf-8").splitlines()
        b = item.dados.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        return ["(arquivo binário)"]
    d = list(difflib.unified_diff(a, b, "atual", "novo", lineterm="", n=0))[2:]
    return d[:linhas] + ([f"... (+{len(d) - linhas} linhas)"] if len(d) > linhas else [])


# ---------- teste dos hooks ----------

def testar_hooks(repo, python, tabela=None):
    """Roda cada hook com entrada vazia: precisa sair com 0 em ate LIMITE_SMOKE_S. Devolve lista de problemas."""
    problemas = []
    vistos = []
    for _, _, script, _ in (HOOKS if tabela is None else tabela):
        if script in vistos:
            continue
        vistos.append(script)
        caminho = Path(repo) / "hooks" / f"{script}.py"
        with tempfile.TemporaryDirectory(prefix="kit-smoke-") as casa:
            env = {k: v for k, v in os.environ.items() if k not in SMOKE_VARIAVEIS_LIMPAS}
            env.update({"HOME": casa, "USERPROFILE": casa, "PYTHONDONTWRITEBYTECODE": "1"})
            try:
                p = subprocess.run([python, "-X", "utf8", str(caminho)], input=b"", capture_output=True,
                                   timeout=LIMITE_SMOKE_S, env=env, cwd=casa)
            except subprocess.TimeoutExpired:
                problemas.append(f"{script}: passou de {LIMITE_SMOKE_S} s com entrada vazia")
                continue
            except OSError as e:
                problemas.append(f"{script}: não consegui rodar ({e})")
                continue
            if p.returncode != 0:
                ultima = (p.stderr.decode("utf-8", "replace").strip().splitlines() or ["sem mensagem"])[-1][:200]
                problemas.append(f"{script}: saiu com código {p.returncode} ({ultima})")
    return problemas


# ---------- backup, aplicar, voltar ----------

def _nome_backup(pasta_backups):
    base = "kit-" + datetime.now().strftime("%Y%m%d-%H%M%S")
    nome, n = base, 1
    while (Path(pasta_backups) / nome).exists():
        n += 1
        nome = f"{base}-{n}"
    return Path(pasta_backups) / nome


def _gravar_manifesto(pasta, dados):
    _escrever(Path(pasta) / "manifesto.json", (json.dumps(dados, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def _recusar_link(caminho, rotulo):
    if Path(caminho).is_symlink():
        raise ErroInstalacao(f"{rotulo} é um link simbólico; não escrevo através de link e não mexi em nada.")


def _conferir_links_da_volta(backup, destino, m):
    """Antes de mexer em qualquer arquivo: nada do backup nem do destino pode ser link."""
    for pasta in (backup, backup / "arquivos", backup / "novos"):
        _recusar_link(pasta, f"backups/{backup.name}/{pasta.relative_to(backup)}".rstrip("/."))
    guardados = list(m.get("substituidos", [])) + list(m.get("aposentados", []))
    for rel in list(m.get("criados", [])) + guardados:
        _recusar_link(destino / rel, rel)
    for rel in guardados:
        _recusar_link(backup / "arquivos" / rel, f"cópia de {rel} no backup")
    # pastas de DENTRO de arquivos/ e novos/ (hooks/, agents/...): link ali levaria a escrita para fora
    for rel in guardados:
        pai = _pai_que_e_link(backup / "arquivos" / rel, rel)
        if pai is not None:
            raise ErroInstalacao(f"cópia de {rel} no backup: a pasta '{pai.name}' é um link simbólico; "
                                 "não escrevo através de link e não mexi em nada.")
    for rel in list(m.get("criados", [])) + guardados + ["settings.json"]:
        pai = _pai_que_e_link(backup / "novos" / rel, rel)
        if pai is not None:
            raise ErroInstalacao(f"novos/{rel}: a pasta '{pai.name}' é um link simbólico; "
                                 "não escrevo através de link e não mexi em nada.")
    if m.get("settings", {}).get("mudou"):
        _recusar_link(destino / "settings.json", "settings.json")
        _recusar_link(backup / "arquivos" / "settings.json", "cópia do settings.json no backup")


def restaurar(backup, destino, m, guardar_atual):
    """Devolve os substituidos, move os criados para <backup>/novos/ e restaura o settings.json.
    m: manifesto JA validado por quem chama (nao releio o arquivo: ele poderia ter sido trocado depois).
    guardar_atual: se o arquivo mudou depois da instalacao, guarda o atual em novos/ antes de trocar."""
    backup, destino = Path(backup), Path(destino)
    _conferir_links_da_volta(backup, destino, m)
    novos = backup / "novos"
    for rel in m.get("criados", []):
        alvo = destino / rel
        if alvo.is_file():
            _mover(alvo, novos / rel)
    for rel in list(m.get("substituidos", [])) + list(m.get("aposentados", [])):
        alvo, copia = destino / rel, backup / "arquivos" / rel
        if not copia.is_file():
            continue
        atual = _ler_bytes(alvo) if alvo.is_file() else None
        if atual is not None and guardar_atual and _sha(atual) != m.get("instalados", {}).get(rel, _sha(copia.read_bytes())):
            _mover(alvo, novos / rel)
        _escrever(alvo, copia.read_bytes(), _modo(copia))
    s = m.get("settings", {})
    if s.get("mudou"):
        alvo = destino / "settings.json"
        atual = _ler_bytes(alvo) if alvo.is_file() else None
        if s.get("existia"):
            if atual is not None and guardar_atual and _sha(atual) != s.get("sha_instalado"):
                _mover(alvo, novos / "settings.json")
            copia = backup / "arquivos" / "settings.json"
            if copia.is_file():
                _escrever(alvo, copia.read_bytes(), _modo(copia) or 0o600)
        elif atual is not None:
            _mover(alvo, novos / "settings.json")


def aplicar(repo, destino, itens, settings_novo, settings_bytes_antes, adicionados, versao, python, gancho,
            negacoes=(), aposentar=(), retirados=()):
    destino = Path(destino)
    pasta_backups = destino / "backups"
    backup = _nome_backup(pasta_backups)
    (backup / "arquivos").mkdir(parents=True)
    settings_caminho = destino / "settings.json"
    settings_existia = settings_bytes_antes is not None
    novo_bytes = None
    muda_settings = bool(adicionados or negacoes or retirados)
    if muda_settings:
        novo_bytes = (json.dumps(settings_novo, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    muda = [i for i in itens if i.muda]
    for i in muda:
        if i.estado == "diferente":
            copia = backup / "arquivos" / i.rel
            copia.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(i.alvo, copia)
    if muda_settings and settings_existia:
        shutil.copy2(settings_caminho, backup / "arquivos" / "settings.json")
    for rel in aposentar:
        copia = backup / "arquivos" / rel
        copia.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(destino / rel, copia)
    manifesto = {
        "versao": versao, "criado_em": datetime.now().isoformat(timespec="seconds"), "destino": str(destino),
        "python": python, "estado": "em andamento", "revertido": False,
        "criados": [i.rel for i in muda if i.estado == "novo"],
        "substituidos": [i.rel for i in muda if i.estado == "diferente"],
        "instalados": {i.rel: _sha(i.dados) for i in muda},
        "aposentados": list(aposentar),
        "hooks_retirados": [f"{e}:{s}" for e, s in retirados],
        "settings": {"existia": settings_existia, "mudou": muda_settings,
                     "sha_instalado": _sha(novo_bytes) if novo_bytes else None},
        "hooks_acrescentados": [f"{e}:{m or '-'}:{s}" for e, m, s in adicionados],
        "negacoes_acrescentadas": list(negacoes),
    }
    _gravar_manifesto(backup, manifesto)
    try:
        for i in muda:
            _escrever(i.alvo, i.dados, _modo(i.alvo) if i.estado == "diferente" else None)
        if novo_bytes is not None:
            modo = _modo(settings_caminho) if settings_existia else None
            _escrever(settings_caminho, novo_bytes, modo or 0o600)
        for rel in aposentar:  # só depois do settings.json: nenhum hook fica apontando para arquivo que saiu
            (destino / rel).unlink()
        if gancho:
            gancho()
    except BaseException:
        restaurar(backup, destino, manifesto, guardar_atual=False)
        manifesto.update({"estado": "desfeito por erro", "revertido": True})
        _gravar_manifesto(backup, manifesto)
        raise
    manifesto["estado"] = "concluído"
    _gravar_manifesto(backup, manifesto)
    return backup, manifesto


def desfazer_por_trava(backup, destino):
    try:
        m = json.loads((Path(backup) / "manifesto.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ErroInstalacao(f"manifesto do backup ilegível ({e}); não mexi em nada.")
    _conferir_manifesto_do_backup(m, destino)
    restaurar(backup, destino, m, guardar_atual=False)
    m.update({"estado": "desfeito pela trava de hash", "revertido": True})
    _gravar_manifesto(backup, m)


RX_NOME_BACKUP = re.compile(r"kit-\d{8}-\d{6}(?:-\d+)?")


def _conferir_pasta_de_backup(p, pasta_backups):
    """--voltar so aceita uma pasta kit-AAAAMMDD-HHMMSS que esteja DENTRO de <destino>/backups (sem link):
    o manifesto.json de qualquer outra pasta nao e confiavel e mandaria o instalador copiar arquivos de la."""
    erro = ErroInstalacao("--voltar só aceita uma pasta de backup do kit dentro de backups/kit-AAAAMMDD-HHMMSS "
                          f"(em {pasta_backups}). Veja a lista: ls '{pasta_backups}'")
    if Path(p).is_symlink():
        raise ErroInstalacao(f"{p} é um link simbólico; --voltar não segue link. " + str(erro))
    real = Path(p).resolve()
    if real.parent != Path(pasta_backups).resolve() or not RX_NOME_BACKUP.fullmatch(real.name) \
            or not RX_NOME_BACKUP.fullmatch(Path(p).name):
        raise erro


def escolher_backup(destino, pedido):
    pasta = Path(destino) / "backups"
    if pedido:
        p = Path(pedido)
        if not p.is_absolute() and not (pasta / p).exists() and p.exists():
            p = p.absolute()
        elif not p.is_absolute():
            p = pasta / p
        _conferir_pasta_de_backup(p, pasta)
        if not (p / "manifesto.json").is_file():
            raise ErroInstalacao(f"Nenhum backup do kit em {p}")
        return p
    candidatos = sorted(pasta.glob("kit-*"), reverse=True) if pasta.is_dir() else []
    for c in candidatos:
        try:
            _conferir_pasta_de_backup(c, pasta)  # so kit-AAAAMMDD-HHMMSS, dentro de backups/ e sem link
        except ErroInstalacao:
            continue
        try:
            m = json.loads((c / "manifesto.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not m.get("revertido"):
            return c
    raise ErroInstalacao("Nenhum backup para voltar (veja a pasta backups/ dentro de ~/.claude).")


def _conferir_manifesto_do_backup(m, destino):
    """O manifesto.json do backup e um arquivo comum: nao confio nele. Todo caminho precisa passar pelas mesmas
    regras do MANIFESTO do repositorio e nao pode passar por pasta que seja link."""
    if not isinstance(m, dict):
        raise ErroInstalacao("manifesto do backup inválido; não mexi em nada.")
    for campo in ("criados", "substituidos", "aposentados"):
        lista = m.get(campo, [])
        if not isinstance(lista, list):
            raise ErroInstalacao(f"manifesto do backup inválido ({campo}); não mexi em nada.")
        for rel in lista:
            try:
                ok = _destino_valido(rel) if isinstance(rel, str) else None
            except ErroInstalacao:
                ok = None
            if ok != rel:
                raise ErroInstalacao(f"manifesto do backup inválido: caminho não permitido ({rel!r}); não mexi em nada.")
            pai = _pai_que_e_link(Path(destino) / rel, rel)
            if pai is not None:
                raise ErroInstalacao(f"{rel}: a pasta '{pai.name}' é um link simbólico; não escrevo através de link. "
                                     "Troque por pasta e rode de novo.")
    if not isinstance(m.get("settings", {}), dict):
        raise ErroInstalacao("manifesto do backup inválido (settings); não mexi em nada.")


def _diff_da_volta(atual, volta, linhas=8):
    """Resumo do que mudaria no arquivo se voltasse (atual -> o de antes): primeiro o que VOLTA (+), depois o que
    SAI (-), no maximo `linhas` de cada. Texto; binario so avisa."""
    try:
        a = (atual or b"").decode("utf-8").splitlines()
        b = (volta or b"").decode("utf-8").splitlines()
    except UnicodeDecodeError:
        return ["    (arquivo binário)"]
    d = list(difflib.unified_diff(a, b, "atual", "depois da volta", lineterm="", n=0))[2:]
    saem = [x for x in d if x.startswith("-")]
    voltam = [x for x in d if x.startswith("+")]
    saida = []
    for nome, grupo in (("volta", voltam), ("sai", saem)):
        if not grupo:
            continue
        saida.append(f"    {nome} {len(grupo)} linha(s):")
        saida += ["    " + x[:120] for x in grupo[:linhas]]
        if len(grupo) > linhas:
            saida.append(f"    ... (+{len(grupo) - linhas} linhas)")
    return saida


def _simular_volta(backup, destino, m):
    destino = Path(destino)
    dizer(f"Simulação: nada foi alterado. Voltaria ao estado anterior à instalação ({backup.name}).")
    inst = m.get("instalados", {})
    for rel in m.get("criados", []):
        if (destino / rel).is_file():
            dizer(f"  - move para backups/{backup.name}/novos/: {rel}")
    for rel in m.get("substituidos", []):
        copia = backup / "arquivos" / rel
        if not copia.is_file():
            continue
        atual = _ler_bytes(destino / rel) if (destino / rel).is_file() else None
        mexeu = atual is not None and _sha(atual) != inst.get(rel)
        dizer(f"  - devolve o seu {rel}" + (" (mudou depois da instalação: o atual vai para novos/)" if mexeu else ""))
        if rel.startswith("hooks/"):
            for linha in _diff_da_volta(atual, _ler_bytes(copia)):
                dizer(linha)
    for rel in m.get("aposentados", []):
        if (backup / "arquivos" / rel).is_file():
            dizer(f"  - devolve o aposentado {rel}")
    s = m.get("settings", {})
    if s.get("mudou"):
        alvo = destino / "settings.json"
        atual = _ler_bytes(alvo) if alvo.is_file() else None
        mexeu = atual is not None and _sha(atual) != s.get("sha_instalado")
        extra = " (mudou depois da instalação: o atual vai para novos/)" if mexeu else ""
        if s.get("existia"):
            dizer("  - settings.json: devolve o de antes" + extra)
            for linha in _diff_da_volta(atual, _ler_bytes(backup / "arquivos" / "settings.json")):
                dizer(linha)
        else:
            dizer("  - settings.json: move o criado pelo kit para novos/" + extra)
    dizer("Não toco: rules/, local/, memory/, projects/, credenciais. Nada é apagado.")
    py_curto = "py" if sistema_atual() == "Windows" else "python3"
    dizer(f'Para voltar de verdade: {py_curto} "{Path(__file__).resolve()}" --voltar "{backup}" --aplicar')


def voltar(destino, pedido, aplicar=True):
    destino = Path(destino)
    backup = escolher_backup(destino, pedido)
    try:
        m = json.loads((backup / "manifesto.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ErroInstalacao(f"manifesto do backup ilegível ({e}); não mexi em nada.")
    _conferir_manifesto_do_backup(m, destino)
    if m.get("revertido"):
        raise ErroInstalacao(f"Esse backup já foi desfeito ({backup.name}). Nenhum backup novo para voltar.")
    if not aplicar:
        _simular_volta(backup, destino, m)
        return 0
    antes = _marcas(destino)
    restaurar(backup, destino, m, guardar_atual=True)
    m.update({"revertido": True, "revertido_em": datetime.now().isoformat(timespec="seconds"),
              "estado": "revertido"})
    _gravar_manifesto(backup, m)
    if antes != _marcas(destino):
        raise ErroInstalacao("rules/, local/ ou memory/ mudou durante a volta; confira antes de seguir")
    dizer(f"Voltei ao estado anterior à instalação ({backup.name}).")
    dizer(f"Substituídos devolvidos: {len(m.get('substituidos', []))}. Criados: {len(m.get('criados', []))}, "
          f"movidos para {backup / 'novos'} (nada foi apagado).")
    dizer("Perfil preservado: rules/, local/ e memory/ não foram tocados.")
    return 0


# ---------- principal ----------

def _lista(titulo, itens, limite, detalhe):
    if not itens:
        return
    dizer(f"{titulo} ({len(itens)}):")
    for x in (itens if detalhe else itens[:limite]):
        dizer(f"  - {x}")
    if not detalhe and len(itens) > limite:
        dizer(f"  ... e mais {len(itens) - limite} (use --detalhe para ver todos)")


def _ler_settings(destino):
    caminho = Path(destino) / "settings.json"
    if caminho.is_symlink():
        raise ErroInstalacao("settings.json é um link simbólico; não escrevo através de link.")
    if not caminho.exists():
        return {}, None
    bruto = _ler_bytes(caminho)
    if bruto is None:
        raise ErroInstalacao("settings.json: não consegui ler")
    try:
        dados = json.loads(bruto.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError) as e:
        raise ErroInstalacao(f"settings.json inválido ({e}). Corrija ou mova o arquivo; não mexi em nada.")
    _conferir_forma(dados)
    return dados, bruto


def _validar_python(python):
    try:
        p = subprocess.run([python, "-c", "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 3)"],
                           capture_output=True, timeout=15, stdin=subprocess.DEVNULL)
    except Exception as e:
        raise ErroInstalacao(f"o Python indicado não roda: {python} ({e})")
    if p.returncode != 0:
        raise ErroInstalacao(f"o Python indicado não serve (precisa do 3.8 ou mais): {python}")


def _principal(args, gancho):
    cfg = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    destino = Path(os.path.abspath(os.path.expanduser(args.destino or cfg or "~/.claude")))
    if args.aplicar:  # simular nao muda nada e nao precisa de trava
        with _trava(destino):
            return _fluxo(args, gancho, destino)
    return _fluxo(args, gancho, destino)


def _fluxo(args, gancho, destino):
    repo = Path(__file__).resolve().parent
    sistema = sistema_atual()
    py_curto = "py" if sistema == "Windows" else "python3"
    if args.voltar is not None:
        return voltar(destino, args.voltar or None, aplicar=args.aplicar)

    manifesto = ler_manifesto((repo / "MANIFESTO.txt").read_text(encoding="utf-8"))
    destinos = [d for _, d in manifesto]
    for _, _, script, _ in HOOKS:
        if f"hooks/{script}.py" not in destinos:
            raise ErroInstalacao(f"o hook {script} está na tabela do instalador mas não no MANIFESTO")
    versao = (repo / "VERSAO").read_text(encoding="utf-8").strip()
    if not RX_VERSAO.fullmatch(versao):
        raise ErroInstalacao("VERSAO inválida")
    python = args.python or sys.executable
    _validar_python(python)
    canal = descobrir_canal(repo, destino, args.canal)
    origem = descobrir_origem(repo, args.origem)
    primeira_vez = not (destino / "kit-versao").exists()

    settings, settings_bytes = _ler_settings(destino)
    hooks_dir = destino / "hooks"
    novo_settings, retirados = retirar_hooks(settings, destino)
    novo_settings, adicionados = acrescentar_hooks(
        novo_settings, lambda s: comando_hook(python, str(hooks_dir / f"{s}.py"), sistema))
    novo_settings, negacoes = acrescentar_negacoes(novo_settings)
    itens = montar_plano(repo, destino, manifesto, versao, canal, origem, repo.as_posix())
    muda = [i for i in itens if i.muda]
    bloqueados = [i for i in itens if i.estado == "bloqueado"]
    aposentar, avisos_ap = aposentados_presentes(destino, novo_settings)

    if not args.aplicar:
        dizer(f"Simulação: nada foi alterado. Kit {versao} (canal {canal}) em {destino}")
        _lista("Cria", [i.rel for i in itens if i.estado == "novo"], 12, args.detalhe)
        sub = [i for i in itens if i.estado == "diferente"]
        if sub:
            dizer(f"Substitui, com backup ({len(sub)}):")
            for i in (sub if args.detalhe else sub[:6]):
                dizer(f"  - {i.rel}")
                for l in _diff_curto(i, 8 if not args.detalhe else 10_000):
                    dizer(f"      {l}")
            if not args.detalhe and len(sub) > 6:
                dizer(f"  ... e mais {len(sub) - 6} (use --detalhe para ver todos)")
        dizer(f"Já iguais: {sum(1 for i in itens if i.estado == 'igual')}.")
        for i in bloqueados:
            dizer(f"NÃO substituo {i.rel}: {i.motivo}")
        _lista("Aposenta (vai para backups/, volta com --voltar)", aposentar, 12, True)
        for a in avisos_ap:
            dizer(f"Aviso: {a}")
        if retirados:
            dizer(f"settings.json: retira {len(retirados)} hook(s) aposentado(s):")
            for e, s in retirados:
                dizer(f"  - {e}: {s}")
        if adicionados:
            dizer(f"settings.json: acrescenta {len(adicionados)} hook(s) (nenhum é apagado ou trocado):")
            for e, m, s in adicionados:
                dizer(f"  - {e}{' [' + m + ']' if m else ''}: {s}")
        if negacoes:
            dizer(f"settings.json: acrescenta {len(negacoes)} negação(ões) de leitura em permissions.deny "
                  "(as suas regras ficam como estão):")
            for r in negacoes:
                dizer(f"  - {r}")
        if not adicionados and not negacoes and not retirados:
            dizer("settings.json: nada a acrescentar.")
        dizer("Não toco: rules/, local/, memory/, projects/, credenciais e chaves do settings.json que não são hooks.")
        passo_da_compactacao(settings, destino)
        dizer(f"Para aplicar: {py_curto} {repo / 'instalar.py'} --aplicar")
        return 0

    if not muda and not adicionados and not negacoes and not retirados and not aposentar:
        dizer(f"Já está em dia: kit {versao} (canal {canal}). Nada a fazer.")
        for i in bloqueados:
            dizer(f"Aviso: não substituí {i.rel}: {i.motivo}")
        for a in avisos_ap:
            dizer(f"Aviso: {a}")
        passo_da_compactacao(settings, destino)
        return 0

    problemas = testar_hooks(repo, python)
    if problemas:
        dizer("Hook com problema: parei antes de mexer em qualquer arquivo.")
        for p in problemas:
            dizer(f"  - {p}")
        return 2

    antes = _marcas(destino)
    try:
        backup, manifesto_b = aplicar(repo, destino, itens, novo_settings, settings_bytes, adicionados, versao,
                                      python, gancho, negacoes, aposentar, retirados)
    except (Exception, KeyboardInterrupt) as e:
        dizer(f"Parei: {e}. Desfiz o que já tinha copiado; confira com --voltar se restar dúvida.")
        return 1
    depois = _marcas(destino)
    if antes != depois:
        desfazer_por_trava(backup, destino)
        mudou = [p + "/" for p, a, d in zip(PASTAS_DO_DONO, antes, depois) if a != d]
        dizer(f"Parei: {', '.join(mudou)} mudou durante a instalação (o instalador não escreve ali). "
              "Desfiz os arquivos do kit; confira o que mexeu nessas pastas.")
        return 3

    dizer(f"Aplicado: kit {versao} (canal {canal}) em {destino}.")
    dizer(f"Criados: {len(manifesto_b['criados'])}. Substituídos: {len(manifesto_b['substituidos'])}. "
          f"Hooks acrescentados: {len(adicionados)}. Negações de leitura acrescentadas: {len(negacoes)}.")
    for i in bloqueados:
        dizer(f"Aviso: não substituí {i.rel}: {i.motivo}")
    if aposentar or retirados:
        dizer(f"Aposentados: {len(aposentar)} arquivo(s) e {len(retirados)} hook(s) do settings.json (guardados no backup).")
    for a in avisos_ap:
        dizer(f"Aviso: {a}")
    dizer(f"Backup: {backup}")
    dizer("Tudo certo; perfil preservado (rules/, local/ e memory/ intocados, hash igual antes e depois).")
    dizer(f"Para ver como voltar: {py_curto} {repo / 'instalar.py'} --voltar (simula); com --aplicar desfaz.")
    dizer("Abra uma sessão nova do Claude Code para os hooks valerem.")
    passo_da_compactacao(settings, destino)
    if primeira_vez:
        dizer(f"Primeira vez nesta máquina: rode {py_curto} ~/.claude/kit/perfil.py (ou /kit-perfil)")
    return 0


def main(argv=None, _gancho=None):
    """_gancho: so para teste (roda depois da copia e antes da conferencia de hash)."""
    ap = argparse.ArgumentParser(prog="instalar.py", description="Instala o kit em ~/.claude (simula sem --aplicar).")
    ap.add_argument("--aplicar", action="store_true", help="instala de verdade (com --voltar: desfaz de verdade)")
    ap.add_argument("--voltar", nargs="?", const="", metavar="PASTA", help="simula desfazer a última instalação (ou a da PASTA); com --aplicar desfaz")
    ap.add_argument("--destino", help="pasta do Claude (padrão: CLAUDE_CONFIG_DIR ou ~/.claude)")
    ap.add_argument("--canal", help="v4 ou main (padrão: o branch deste clone)")
    ap.add_argument("--origem", help="dono/repositório no GitHub (padrão: o remote deste clone)")
    ap.add_argument("--python", help="interpretador gravado nos hooks (padrão: o que roda este script)")
    ap.add_argument("--detalhe", action="store_true", help="na simulação, mostra todos os arquivos e diferenças")
    args = ap.parse_args(argv)
    try:
        return _principal(args, _gancho)
    except ErroInstalacao as e:
        dizer(f"Parei: {e}")
        return 2


if __name__ == "__main__":
    for _f in (sys.stdout, sys.stderr):
        try:
            _f.reconfigure(encoding="utf-8")
        except Exception:
            pass
    sys.exit(main())
