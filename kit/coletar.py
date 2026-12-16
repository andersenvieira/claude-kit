#!/usr/bin/env python3
"""Coletor do estado da maquina: SEM IA, so leitura, pensado para rodar de tempos em tempos.

  coletar.py              mostra o resumo na tela. Nao grava nada.
  coletar.py --atualizar  grava o resumo em ~/.claude/local/estado-maquina.md (modo 600) e o retrato da coleta em
                          ~/.claude/local/estado-maquina.json (e dele que sai o "o que mudou desde a ultima coleta").

O resumo tem no maximo 40 linhas: sistema e versoes (python, git, claude), disco, tarefas agendadas (so a contagem),
portas em escuta (sem endereco), servicos em execucao e, quando ja existe coleta anterior, o que mudou
(disco so conta com 5 pontos a mais/menos ou ao cruzar 80% e 90%). A sessao do Claude le esse arquivo antes de
explorar a maquina, em vez de rodar tudo de novo.

Nunca coleta nem grava: nome de usuario ou de dominio, endereco IP/MAC, variavel de ambiente, linha de comando de
processo, conteudo do crontab, .env, chaves, credenciais. Nome com senha/token/chave/e-mail/telefone/CPF vira [omitido].
Comando que falha ou nao existe: aquela fonte fica "nao coletada" (nunca derruba as outras).
Este script NAO instala agendamento. Para rodar sozinho, o dono agenda (cron no Linux, Tarefa Agendada no Windows);
exemplos no README. Linux e Windows; Windows sem CIM/WMI (disco por .NET, netstat decodificado como cp850)."""
import argparse
import ctypes  # GetLogicalDrives/GetDriveTypeW no Windows (em outro sistema nao e chamado)
import json
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import perfil as pf  # noqa: E402  (mesma pasta: reaproveita parsers, filtro e gravacao segura)

MAX_LINHAS = 40
LARGURA = 110
LINHAS_SERVICOS, LINHAS_PORTAS, LINHAS_DISCO, LINHAS_MUDANCAS = 12, 5, 3, 10
PONTOS_DISCO = 5
FAIXAS_DISCO = (80, 90)
# Porta de origem temporaria (efemera): serve conexao de passagem e muda a cada coleta. Fica na lista do resumo,
# mas nao conta como "mudou" (Linux a partir de 32768, Windows a partir de 49152).
PORTA_EFEMERA = {"Windows": 49152, "Linux": 32768}
LIMITE_RETRATO = 1_000_000
RX_VERSAO = re.compile(r"(?<![\w.])(\d{1,4}(?:\.\d{1,5}){1,3})")
RX_DF_NAO_E_DISCO = re.compile(r"^(?:tmpfs|devtmpfs|udev|overlay|squashfs|efivarfs|none|shm|ramfs|proc|sysfs|cgroup\S*)$", re.I)
# /home/<alguem> montado a parte (home criptografada, disco do usuario) traz o login no caminho: fica de fora
RX_MONTAGEM_IGNORADA = re.compile(r"^/(?:(?:dev|proc|sys|run|snap|media|boot/efi)(?:/|$)|home/.)")
RX_PONTO = re.compile(r"/[\w./-]{0,60}|/")
PS_UTF8 = pf.PS_UTF8


# ---------- comandos (so leitura) ----------

def comandos_estado(sistema):
    if sistema == "Windows":
        return {
            "servicos": pf.comandos("Windows")["servicos"],
            "servicos_alt": ["sc", "query"],
            "portas": ["netstat", "-ano", "-p", "TCP"],
            "agendamentos": ["schtasks", "/query", "/fo", "csv", "/nh"],
            # .NET, sem CIM/WMI: "C:\|63" por disco fixo e pronto (letra e percentual usado; nada de nome de volume)
            "disco": ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                      PS_UTF8 + "[System.IO.DriveInfo]::GetDrives() | Where-Object { $_.DriveType -eq 'Fixed' -and "
                      "$_.IsReady -and $_.TotalSize -gt 0 } | ForEach-Object { $_.Name + '|' + "
                      "[int](100 * ($_.TotalSize - $_.AvailableFreeSpace) / $_.TotalSize) }"],
            "git": ["git", "--version"],
            "claude": ["claude", "--version"],
        }
    c = pf.comandos(sistema)
    return {"servicos": c["servicos"], "portas": c["portas"], "agendamentos": c["agendamentos"],
            "disco": ["df", "-P", "-l"], "git": ["git", "--version"], "claude": ["claude", "--version"]}


def executar_de(sistema=None, timeout=8):
    """Executor de verdade: programa do sistema por caminho completo, git/claude so pelo PATH absoluto (nunca pela
    pasta atual); roda sem shell; saida decodificada. Nao achou o programa: a fonte fica 'nao coletada'."""
    sistema = sistema or pf.sistema_atual()

    def executar(args):
        return pf._executar(list(args), timeout=timeout, sistema=sistema)

    return executar


# ---------- leitura da saida ----------

def disco_linux(saida):
    """df -P -l -> {ponto de montagem: % usado}. So disco de verdade; sem sistema virtual, pendrive nem nome de usuario."""
    achados = {}
    for l in pf._linhas(saida):
        c = l.split()
        if len(c) < 6 or not c[4].endswith("%") or not c[4][:-1].isdigit() or RX_DF_NAO_E_DISCO.match(c[0]):
            continue
        ponto = " ".join(c[5:])
        if RX_MONTAGEM_IGNORADA.match(ponto) or not RX_PONTO.fullmatch(ponto) or pf._linha_sensivel(ponto):
            continue
        achados[ponto] = min(int(c[4][:-1]), 100)
    return achados


def disco_windows(saida):
    achados = {}
    for l in pf._linhas(saida):
        m = re.fullmatch(r"([A-Za-z]:)\\?\|(\d{1,3})", l)
        if m:
            achados[m.group(1).upper()] = min(int(m.group(2)), 100)
    return achados


def _unidades_windows():
    """Letras dos discos fixos, sem WMI: GetLogicalDrives + GetDriveTypeW (3 = fixo). Falha: lista vazia."""
    try:
        mascara = ctypes.windll.kernel32.GetLogicalDrives()
        saida = []
        for i in range(26):
            raiz = f"{chr(65 + i)}:\\"
            if mascara & (1 << i) and ctypes.windll.kernel32.GetDriveTypeW(raiz) == 3:
                saida.append(raiz)
        return saida
    except Exception:
        return []


def _disco_por_shutil(unidades):
    achados = {}
    for raiz in unidades:
        try:
            u = shutil.disk_usage(raiz)
            if u.total > 0:
                achados[raiz[:2].upper()] = min(round(100 * u.used / u.total), 100)
        except OSError:
            continue
    return achados


def versao_de(saida):
    t = str(saida or "")[:300]
    m = RX_VERSAO.search(t)
    return m.group(1) if m else None


# ---------- coleta ----------

def _tentar(f):
    try:
        return f()
    except Exception:
        return None


def coletar_estado(sistema=None, executar=None, os_texto=None, python=None):
    sistema = sistema or pf.sistema_atual()
    executar = executar or executar_de(sistema)
    cmd = comandos_estado(sistema)
    d = {"sistema": sistema, "sistema_txt": os_texto if os_texto is not None else _tentar(lambda: pf._os_texto(sistema)) or sistema}

    def servicos():
        if sistema == "Windows":
            s = executar(cmd["servicos"])
            if s is not None:
                return pf.servicos_powershell(s)
            s = executar(cmd["servicos_alt"])
            return pf.servicos_sc(s) if s is not None else None
        s = executar(cmd["servicos"])
        return pf.servicos_systemd(s) if s is not None else None

    def portas():
        p = executar(cmd["portas"])
        if p is None:
            return None
        return pf.portas_netstat(p) if sistema == "Windows" else pf.portas_ss(p)

    def agendamentos():
        a = executar(cmd["agendamentos"])
        if a is None:
            return None
        return pf.contar_schtasks(a) if sistema == "Windows" else pf.contar_crontab(a)

    def disco():
        s = executar(cmd["disco"])
        if s is not None:
            r = disco_windows(s) if sistema == "Windows" else disco_linux(s)
            if r:
                return r
        if sistema == "Windows":
            return _disco_por_shutil(_unidades_windows()) or None
        return None

    d["servicos"] = _tentar(servicos)
    d["portas"] = _tentar(portas)
    d["agendamentos"] = _tentar(agendamentos)
    d["disco"] = _tentar(disco)
    versoes = {"python": python or "%d.%d.%d" % tuple(sys.version_info[:3])}
    for nome in ("git", "claude"):
        v = _tentar(lambda: versao_de(executar(cmd[nome])))
        if v:
            versoes[nome] = v
    d["versoes"] = versoes
    return d


# ---------- o que mudou ----------

def _faixa(p):
    return sum(1 for f in FAIXAS_DISCO if p >= f)


def _efemera(item, sistema):
    """'50000/rede' -> True se a porta e temporaria no sistema (so para comparar; nunca esconde da lista)."""
    porta = str(item).split("/")[0]
    return porta.isdigit() and int(porta) >= PORTA_EFEMERA.get(sistema, PORTA_EFEMERA["Linux"])


def _cortar(itens, limite=6):
    itens = list(itens)
    return ", ".join(pf._item(i) for i in itens[:limite]) + (f" (+{len(itens) - limite})" if len(itens) > limite else "")


def mudancas(antes, depois):
    """Linhas curtas do que mudou entre dois retratos. Fonte que falhou em um dos lados nao gera mudanca falsa."""
    saida = []
    if not isinstance(antes, dict) or not isinstance(depois, dict):
        return saida
    for chave, rotulo_novo, rotulo_fora in (("servicos", "serviços iniciados", "serviços parados"),
                                            ("portas", "portas abertas", "portas fechadas")):
        a, b = antes.get(chave), depois.get(chave)
        if isinstance(a, list) and isinstance(b, list):
            # o retrato guarda o nome ja filtrado; os dois lados passam pelo mesmo filtro
            a, b = {pf._item(i) for i in a}, {pf._item(i) for i in b}
            if chave == "portas":
                sistema = depois.get("sistema")
                a, b = {i for i in a if not _efemera(i, sistema)}, {i for i in b if not _efemera(i, sistema)}
            novos, fora = sorted(b - a), sorted(a - b)
            if novos:
                saida.append(f"{rotulo_novo}: {_cortar(novos)}")
            if fora:
                saida.append(f"{rotulo_fora}: {_cortar(fora)}")
    a, b = antes.get("agendamentos"), depois.get("agendamentos")
    if isinstance(a, int) and isinstance(b, int) and a != b:
        saida.append(f"tarefas agendadas: {a} -> {b}")
    a, b = antes.get("disco"), depois.get("disco")
    if isinstance(a, dict) and isinstance(b, dict):
        a, b = {pf._item(k): v for k, v in a.items()}, {pf._item(k): v for k, v in b.items()}
        for ponto in sorted(set(a) & set(b)):
            x, y = a[ponto], b[ponto]
            if abs(y - x) >= PONTOS_DISCO or _faixa(x) != _faixa(y):
                saida.append(f"disco {ponto}: {x}% -> {y}%")
        for ponto in sorted(set(b) - set(a)):
            saida.append(f"disco novo {ponto}: {b[ponto]}%")
    a, b = antes.get("versoes"), depois.get("versoes")
    if isinstance(a, dict) and isinstance(b, dict):
        for nome in sorted(set(a) & set(b)):
            if a[nome] != b[nome]:
                saida.append(f"{nome} {a[nome]} -> {b[nome]}")
    return saida


# ---------- texto ----------

def _quebrar(prefixo, itens, limite_linhas):
    """Lista em linhas de ate LARGURA colunas; passou do limite de linhas, corta e diz quantos faltaram."""
    itens = [pf._item(i) for i in itens]
    linhas, atual, usados = [], prefixo, 0
    for n, item in enumerate(itens):
        pedaco = item + ("," if n < len(itens) - 1 else "")
        if len(atual) + len(pedaco) + 1 > LARGURA and atual.strip() and atual.strip() != prefixo.strip():
            linhas.append(atual.rstrip())
            atual = "  "
        if len(linhas) >= limite_linhas:
            break
        atual += ("" if atual.endswith(" ") else " ") + pedaco
        usados = n + 1
    else:
        linhas.append(atual.rstrip())
        return linhas
    resto = len(itens) - usados
    if atual.strip() and len(linhas) < limite_linhas:
        linhas.append(atual.rstrip())
    linhas[-1] = linhas[-1].rstrip(",") + f" ... (+{resto})"
    return linhas


def _secao(titulo, itens, limite_linhas, motivo="não coletado"):
    if itens is None:
        return [f"- {titulo}: {motivo}"]
    if not itens:
        return [f"- {titulo} (0): nenhum"]
    return _quebrar(f"- {titulo} ({len(itens)}):", itens, limite_linhas)


def montar_estado(d, anterior, agora):
    versoes = d.get("versoes") or {}
    vtxt = ", ".join(f"{k} {v}" for k, v in versoes.items())
    linhas = [f"# Estado da máquina (coletar.py, {agora}; só leitura, sem endereços)",
              f"- Sistema: {d.get('sistema_txt') or d.get('sistema')}" + (f"; {vtxt}" if vtxt else "")]
    disco = d.get("disco")
    if disco is None:
        linhas.append("- Disco: não coletado")
    elif not disco:
        linhas.append("- Disco: nenhum")
    else:
        linhas += _quebrar("- Disco:", [f"{p} {v}%" for p, v in sorted(disco.items())], LINHAS_DISCO)
    ag = d.get("agendamentos")
    linhas.append("- Tarefas agendadas: " + ("não coletado" if ag is None else str(ag)) + (" (só a contagem)" if ag is not None else ""))
    linhas += _secao("Portas em escuta", d.get("portas"), LINHAS_PORTAS, "não coletado")
    linhas += _secao("Serviços em execução", d.get("servicos"), LINHAS_SERVICOS, "não coletado")
    if not anterior:
        linhas.append("## Mudou: primeira coleta (sem comparação)")
    else:
        desde = anterior.get("quando") or "a coleta anterior"
        ms = mudancas(anterior, d)
        if not ms:
            linhas.append(f"## Sem mudança desde {desde}")
        else:
            linhas.append(f"## Mudou desde {desde}")
            linhas += [f"- {m}" for m in ms[:LINHAS_MUDANCAS]]
            if len(ms) > LINHAS_MUDANCAS:
                linhas.append(f"- ... (+{len(ms) - LINHAS_MUDANCAS} mudanças)")
    linhas = [l[:200] for l in linhas]
    if len(linhas) > MAX_LINHAS:  # rede de seguranca: nunca passa do limite
        linhas = linhas[:MAX_LINHAS - 1] + [f"... (+{len(linhas) - MAX_LINHAS + 1} linhas cortadas)"]
    return pf.filtrar("\n".join(linhas) + "\n")[0]


# ---------- retrato anterior (arquivo comum: nao confio nele) ----------

def _lista_de_texto(v):
    if not isinstance(v, list) or len(v) > 5000:
        return None
    return [x[:120] for x in v if isinstance(x, str)]


def ler_retrato(caminho):
    try:
        p = Path(caminho)
        if p.is_symlink() or not p.is_file():
            return None
        with open(p, "rb") as f:
            bruto = json.loads(f.read(LIMITE_RETRATO).decode("utf-8", errors="replace"))
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(bruto, dict):
        return None
    r = {"quando": bruto["quando"][:40] if isinstance(bruto.get("quando"), str) else None}
    r["servicos"] = _lista_de_texto(bruto.get("servicos"))
    r["portas"] = _lista_de_texto(bruto.get("portas"))
    ag = bruto.get("agendamentos")
    r["agendamentos"] = ag if isinstance(ag, int) and not isinstance(ag, bool) else None
    dk = bruto.get("disco")
    r["disco"] = {k[:60]: v for k, v in dk.items() if isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool)} \
        if isinstance(dk, dict) else None
    vs = bruto.get("versoes")
    r["versoes"] = {k[:20]: v[:30] for k, v in vs.items() if isinstance(k, str) and isinstance(v, str)} \
        if isinstance(vs, dict) else None
    return r


def retrato_de(d, agora):
    """O que fica guardado para a proxima comparacao: so os campos usados, ja filtrados item a item."""
    return {"quando": agora,
            "servicos": None if d.get("servicos") is None else [pf._item(i) for i in d["servicos"]],
            "portas": d.get("portas"),
            "agendamentos": d.get("agendamentos"),
            "disco": None if d.get("disco") is None else {pf._item(k): v for k, v in d["disco"].items()},
            "versoes": d.get("versoes")}


# ---------- principal ----------

def main(argv=None, executar=None, sistema=None, agora=None, os_texto=None, python=None):
    ap = argparse.ArgumentParser(prog="coletar.py", description="Estado da máquina (só leitura; grava só com --atualizar).")
    ap.add_argument("--atualizar", action="store_true", help="grava local/estado-maquina.md (e o retrato da coleta)")
    args = ap.parse_args(argv)
    sistema = sistema or pf.sistema_atual()
    agora = agora or datetime.now().strftime("%Y-%m-%d %H:%M")
    claude = pf.claude_dir()
    alvo_md = claude / "local" / "estado-maquina.md"
    alvo_js = claude / "local" / "estado-maquina.json"

    d = coletar_estado(sistema=sistema, executar=executar, os_texto=os_texto, python=python)
    anterior = ler_retrato(alvo_js)
    texto = montar_estado(d, anterior, agora)
    if not args.atualizar:
        print(texto.rstrip("\n"))
        print("\nNada foi gravado. Para gravar: coletar.py --atualizar")
        return 0
    try:
        pf._gravar(alvo_md, texto)
        pf._gravar(alvo_js, json.dumps(retrato_de(d, agora), ensure_ascii=False, indent=1) + "\n")
    except OSError as e:
        print(f"Parei: {e}")
        return 2
    n = len(mudancas(anterior, d)) if anterior else 0
    print(f"Atualizado: {alvo_md} ({len(texto.splitlines())} linhas, {n} mudança(s) desde a coleta anterior)")
    return 0


if __name__ == "__main__":
    for _f in (sys.stdin, sys.stdout):
        try:
            _f.reconfigure(encoding="utf-8")
        except Exception:
            pass
    sys.exit(main())
