#!/usr/bin/env python3
"""Mapa de assuntos: índice dos ESTADO_*.md gerado dos cabeçalhos (sem IA, custo zero de token).

  mapa.py                gera ~/docs/MAPA.md
  mapa.py busca <termo>  só as linhas que casam (assunto, projeto, palavra, resumo), até 10
  mapa.py abertos        só o que tem pendência
  mapa.py frentes        abertos agrupados por projeto, numerados (para triagem)
  mapa.py marcar <ESTADO_X> <aberto|pausado|fechado|arquivado>   troca o status no cabeçalho
  mapa.py checar         ESTADO sem cabeçalho, >60 linhas, relaciona quebrado
  mapa.py iniciar        põe cabeçalho rascunho nos ESTADO que não têm (não toca nos que têm)
  mapa.py defasados      ESTADO cuja data ficou para trás do que mudou de fato (git, arquivos, deploy, Gemini)

Cabeçalho (primeiras linhas do ESTADO):
---
assunto: nome curto
projeto: EXEMPLO
palavras: cartão, uid, passarelli
status: aberto | pausado | fechado | arquivado
relaciona: ESTADO_X, ESTADO_Y
atualizado: 2026-10-12
resumo: uma linha
---
"""
import os
import re
import sys
import unicodedata
from datetime import date, datetime
from pathlib import Path

# Windows usa cp1252 por padrão: entrada/saída do hook sempre em UTF-8.
for _f in (sys.stdin, sys.stdout):
    try:
        _f.reconfigure(encoding="utf-8")
    except Exception:
        pass

HOME = Path.home()
RAIZES = [HOME / "docs", HOME / "dev" / "docs"] + sorted((HOME / "dev").glob("*/docs"))
SAIDA = HOME / "docs" / "MAPA.md"
MAX_ATIVOS = 5
CAMPOS = ["assunto", "projeto", "palavras", "status", "relaciona", "atualizado", "resumo"]
LIMITE = 60


def achar():
    """ESTADO ativos (docs/ e docs/arquivo/**). Ignora HISTORICO, FICHA, REGRAS, PLANO."""
    vistos = []
    for r in RAIZES:
        if r.is_dir():
            vistos += [p for p in r.rglob("ESTADO*.md") if "node_modules" not in p.parts]
    return sorted(set(vistos))


def cabecalho(texto):
    m = re.match(r"---\n(.*?)\n---\n", texto, re.S)
    if not m:
        return None, texto
    d = {}
    for ln in m.group(1).splitlines():
        if ":" in ln:
            k, v = ln.split(":", 1)
            d[k.strip()] = v.strip()
    return d, texto[m.end():]


def projeto_de(p):
    partes = p.parts
    if "dev" in partes:
        i = partes.index("dev")
        if i + 1 < len(partes) and partes[i + 1] != "docs":
            return partes[i + 1]
    return "GERAL"


def ler(p):
    texto = p.read_text(encoding="utf-8", errors="ignore")
    d, corpo = cabecalho(texto)
    return d, texto, len(texto.splitlines())


def norm(s):
    s = unicodedata.normalize("NFD", s.lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def lista(valor):
    return [x.strip() for x in (valor or "").split(",") if x.strip()]


def registros():
    out = []
    for p in achar():
        d, texto, n = ler(p)
        out.append({"path": p, "linhas": n, "d": d, "texto": texto})
    return out


RX_FALTA = re.compile(r"^##\s*(falta|pend[eê]ncias?|pr[oó]xima a[cç][aã]o|pendente)[^\n]*\n(.*?)(?=^## |\Z)",
                       re.S | re.M | re.I)
RX_ITEM = re.compile(r"(?m)^([0-9]+[a-z]?|[A-Z])\.\s")
LIMITE_ITEM = 700
LIMITE_CHARS = 8200


def itens_falta(texto):
    """[(chave, tamanho_em_caracteres), ...] de cada item do '## Falta' (ou seção equivalente)."""
    m = RX_FALTA.search(texto)
    if not m:
        return []
    corpo = m.group(2)
    marcas = list(RX_ITEM.finditer(corpo))
    out = []
    for i, mm in enumerate(marcas):
        fim = marcas[i + 1].start() if i + 1 < len(marcas) else len(corpo)
        out.append((mm.group(1), fim - mm.start()))
    return out


def rascunho(p, texto):
    """Cabeçalho provisório a partir de nome, caminho, data e seções do arquivo."""
    nome = re.sub(r"^ESTADO[-_]?", "", p.stem).replace("_", " ").replace("-", " ").strip().lower() or p.stem
    titulo = next((l.lstrip("# ").strip() for l in texto.splitlines() if l.startswith("# ")), "")
    sec = re.search(r"^##\s*(falta|pend[eê]ncias?|pr[oó]xima a[cç][aã]o|pendente)[^\n]*\n(.*?)(?=^## |\Z)",
                    texto, re.S | re.M | re.I)
    corpo = sec.group(2).strip().lower() if sec else ""
    aberto = bool(corpo) and not re.match(r"^(-\s*)?(nada|nenhuma|sem pend|tudo fechado)", corpo)
    mt = datetime.fromtimestamp(p.stat().st_mtime).date().isoformat()
    return {"assunto": nome, "projeto": projeto_de(p), "palavras": nome.replace(" ", ", "),
            "status": "aberto" if aberto else "fechado", "relaciona": "", "atualizado": mt,
            "resumo": titulo[:110]}


def iniciar():
    n = 0
    for r in registros():
        if r["d"] is None:
            texto = r["path"].read_text(encoding="utf-8", errors="ignore")
            h = rascunho(r["path"], texto)
            bloco = "---\n" + "\n".join(f"{k}: {h[k]}" for k in CAMPOS) + "\n---\n"
            r["path"].write_text(bloco + texto, encoding="utf-8")
            n += 1
    print(f"{n} cabeçalhos rascunho criados (revisar palavras/relaciona/status).")


def gerar():
    regs = [r for r in registros() if r["d"]]
    por_proj = {}
    idx = {}
    for r in regs:
        d = r["d"]
        por_proj.setdefault(d.get("projeto", "?"), []).append(r)
        for w in lista(d.get("palavras")) + [d.get("assunto", "")]:
            if w:
                idx.setdefault(norm(w), set()).add(d.get("assunto", r["path"].stem))
    L = [f"# MAPA de assuntos (gerado por ~/.claude/bin/mapa.py em {date.today()} — não editar à mão)",
         "Uso: `mapa.py busca <palavra>` antes de ler qualquer ESTADO. Cabeçalho de cada ESTADO é a fonte.", ""]
    for proj in sorted(por_proj):
        L.append(f"## {proj}")
        L.append("| assunto | status | palavras | resumo | arquivo |")
        L.append("|---|---|---|---|---|")
        for r in sorted(por_proj[proj], key=lambda r: r["d"].get("assunto", "")):
            d = r["d"]
            rel = str(r["path"]).replace(str(HOME), "~")
            L.append(f"| {d.get('assunto','')} | {d.get('status','')} | {d.get('palavras','')} | "
                     f"{d.get('resumo','')} | {rel} |")
        L.append("")
    L.append("## Índice de palavras → assuntos")
    for w in sorted(idx):
        L.append(f"- **{w}**: {'; '.join(sorted(idx[w]))}")
    SAIDA.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"{SAIDA}: {len(regs)} assuntos, {len(idx)} palavras.")


def linha(r):
    d = r["d"] or {}
    rel = str(r["path"]).replace(str(HOME), "~")
    rel_ = f" → {d['relaciona']}" if d.get("relaciona") else ""
    return (f"[{d.get('status','?')}] {d.get('projeto','?')}/{d.get('assunto','?')} — "
            f"{d.get('resumo','')} ({rel}){rel_}")


def busca(termo):
    t = norm(termo)
    achados = []
    for r in registros():
        d = r["d"]
        if not d:
            continue
        alvo = norm(" ".join([d.get("assunto", ""), d.get("projeto", ""), d.get("palavras", ""),
                              d.get("resumo", ""), r["path"].name]))
        if t in alvo:
            achados.append(r)
    for r in achados[:10]:
        print(linha(r))
    if len(achados) > 10:
        print(f"... +{len(achados) - 10} (refine o termo)")
    if not achados:
        print("nada achado")


def abertos():
    for r in registros():
        if r["d"] and r["d"].get("status") == "aberto":
            d = r["d"]
            print(f"- {d.get('projeto')}/{d.get('assunto')}: {d.get('resumo','')} ({str(r['path']).replace(str(HOME), '~')})")


def frentes():
    abs_ = [r for r in registros() if r["d"] and r["d"].get("status") == "aberto"]
    abs_.sort(key=lambda r: (r["d"].get("projeto", "?"), -r["path"].stat().st_mtime))
    pj = None
    for i, r in enumerate(abs_, 1):
        d = r["d"]
        if d.get("projeto") != pj:
            pj = d.get("projeto")
            print(f"\n{pj}")
        dt = datetime.fromtimestamp(r["path"].stat().st_mtime).strftime("%d/%m")
        print(f"{i:>3}. {dt} {d.get('assunto')} — {d.get('resumo','')} [{r['path'].stem}]")
    print(f"\n{len(abs_)} abertos (meta ≤{MAX_ATIVOS})")


def marcar(nome, status):
    if status not in ("aberto", "pausado", "fechado", "arquivado"):
        sys.exit(f"status inválido: {status}")
    alvo = [r for r in registros() if r["path"].stem == nome.removesuffix(".md")]
    if len(alvo) != 1:
        sys.exit(f"{len(alvo)} arquivos com o nome {nome}")
    p = alvo[0]["path"]
    _, t, _ = ler(p)
    novo, n = re.subn(r"(?m)^status:.*$", f"status: {status}", t, count=1)
    if not n:
        sys.exit(f"sem campo status: {p}")
    p.write_text(novo, encoding="utf-8")
    print(f"{p.stem}: {status}")


def abertura(teto=1200):
    """Bloco curto para o início de sessão: os mais recentes primeiro (mtime). Prioridade 1 que ficar fora dos 5 sai numa linha "Fixo"."""
    try:
        from cerebro_custo import franquia_alta
        aviso = franquia_alta()
    except Exception:
        aviso = None
    if aviso:
        print(aviso)
    abs_ = [r for r in registros() if r["d"] and r["d"].get("status") == "aberto"]
    abs_.sort(key=lambda r: -r["path"].stat().st_mtime)
    por_proj = {}
    for r in abs_:
        pj = r["d"].get("projeto", "?")
        por_proj[pj] = por_proj.get(pj, 0) + 1
    contagem = "Abertos por projeto: " + " · ".join(
        f"{k} {v}" for k, v in sorted(por_proj.items(), key=lambda kv: -kv[1]))
    rodape = f"\n{contagem} (total {len(abs_)})\n0. assunto novo · ver 10 · ver 15 · ver todos (`mapa.py abertos`)"
    itens = abs_[:5]
    fora = [r for r in abs_[5:] if r["d"].get("prioridade") == "1"]
    linha_fixo = ""
    if fora:
        linha_fixo = "\nFixo: " + " · ".join(
            f"{r['d'].get('projeto')}/{r['d'].get('assunto')} (prioridade 1, {str(r['path']).replace(str(HOME), '~')})"
            for r in fora)
    cab = "Retomada (mais recente primeiro; ESTADO = caminho abaixo):"
    rodape = linha_fixo + rodape
    fixo = len(cab) + len(rodape)
    def item(i, r, corte):
        d = r["d"]
        dt = datetime.fromtimestamp(r["path"].stat().st_mtime).strftime("%d/%m %H:%M")
        res = d.get("resumo", "")
        res = res if len(res) <= corte else res[:corte - 1] + "…"
        longo = " LONGO" if r["linhas"] > LIMITE or len(r["texto"]) > LIMITE_CHARS else ""
        return f"\n{i}. {dt} {d.get('projeto')}/{d.get('assunto')}: {res} ({str(r['path']).replace(str(HOME), '~')}){longo}"
    for corte in (110, 90, 70, 50, 30):
        corpo = "".join(item(i, r, corte) for i, r in enumerate(itens, 1))
        if fixo + len(corpo) <= teto:
            break
    print(cab + corpo + rodape)


def checar():
    regs = registros()
    nomes = {r["path"].stem for r in regs}
    probs = []
    for r in regs:
        d, p = r["d"], str(r["path"]).replace(str(HOME), "~")
        if not d:
            probs.append(f"sem cabeçalho: {p}")
            continue
        for c in CAMPOS:
            if not d.get(c) and c != "relaciona":
                probs.append(f"campo '{c}' vazio: {p}")
        if r["linhas"] > LIMITE and d.get("status") != "arquivado":
            probs.append(f"{r['linhas']} linhas (>{LIMITE}): {p}")
        if d.get("status") != "arquivado":
            n_chars = len(r["texto"])
            if n_chars > LIMITE_CHARS:
                probs.append(f"{n_chars} caracteres (>{LIMITE_CHARS}): {p}")
            for chave, tam in itens_falta(r["texto"]):
                if tam > LIMITE_ITEM:
                    probs.append(f"item '{chave}' com {tam} caracteres (>{LIMITE_ITEM}): {p}")
        for x in lista(d.get("relaciona")):
            if x not in nomes:
                probs.append(f"relaciona inexistente '{x}': {p}")
    n_ab = sum(1 for r in regs if r["d"] and r["d"].get("status") == "aberto")
    if n_ab > MAX_ATIVOS:
        probs.append(f"{n_ab} abertos (>{MAX_ATIVOS}): pausar com `mapa.py marcar ESTADO_X pausado`")
    print("\n".join(probs) if probs else "0 problemas")
    return len(probs)


# Pasta de produção com logs/deploy.log (opcional): defina KIT_PROD, ex. /var/www/meusite
PROD = Path(os.environ["KIT_PROD"]) if os.environ.get("KIT_PROD") else None
RX_CAM = re.compile(r"(?:~|" + re.escape(str(Path.home())) + r"|/opt|/etc|/var/www)/[A-Za-z0-9_./\-]{2,}")
RX_BLOB = re.compile(rb"(?:" + re.escape(str(Path.home())).encode() + rb"|/opt|/etc|/var/www)/[A-Za-z0-9_./\-]{3,}")


def _data_estado(d, p):
    """Data base: a mais recente entre atualizado: e revisado: (conferido sem mudança); senão o mtime."""
    datas = []
    for campo in ("atualizado", "revisado"):
        try:
            datas.append(datetime.fromisoformat(str(d.get(campo, ""))[:10]))
        except ValueError:
            pass
    return max(datas) if datas else datetime.fromtimestamp(p.stat().st_mtime)


def _gemini():
    """[(quando, caminho)] editados pelo Gemini/Antigravity (edit/write e comandos que gravam). Só leitura."""
    import json
    out = []
    grava = re.compile(r"(sed -i|>>?|\btee\b|\bcp\b|\bmv\b|install -)")
    for f in (HOME / ".gemini").glob("*/brain/*/.system_generated/logs/transcript.jsonl"):
        for ln in f.open(encoding="utf-8", errors="ignore"):
            try:
                o = json.loads(ln)
                quando = datetime.fromisoformat(o.get("created_at", "").replace("Z", "+00:00")).astimezone().replace(tzinfo=None)
            except (ValueError, TypeError):
                continue
            for t in o.get("tool_calls") or []:
                args = t.get("args") or {}
                if t.get("name") in ("edit_file", "write_file"):
                    cam = str(args.get("Path") or args.get("TargetFile") or "").strip('"')
                    if cam:
                        out.append((quando, cam))
                elif t.get("name") == "run_command":
                    cmd = str(args.get("CommandLine") or args.get("Command") or "")
                    if grava.search(cmd):
                        out += [(quando, m.decode().rstrip(".,;)'\"")) for m in RX_BLOB.findall(cmd.encode())]
    return out


def _deploys():
    out = []
    if PROD is None:
        return out
    try:
        for ln in (PROD / "logs" / "deploy.log").read_text(errors="ignore").splitlines():
            partes = [x.strip() for x in ln.split("|")]
            if len(partes) > 1:
                out.append((datetime.fromisoformat(partes[0][:19]), partes[1]))
    except (OSError, ValueError):
        pass
    return out


def _mt(c):
    try:
        return datetime.fromtimestamp(c.stat().st_mtime)
    except OSError:
        return None


def _arquivo_util(c):
    """Arquivo de verdade (não pasta, não log/cache/vendor, não doc do cérebro)."""
    txt = str(c)
    if c.name in (".claude.json", "settings.json", "settings.local.json"):
        return False
    ruido = ("/vendor/", "/node_modules/", "/storage/", "/.git/", "/logs/", "/cache/", "/.gemini/", "/backups/")
    try:
        if c.is_dir():
            return False
    except OSError:
        pass
    return (c.suffix and not any(x in txt + "/" for x in ruido) and not c.suffix == ".log"
            and not re.match(r"(ESTADO|HISTORICO|MAPA)", c.name))


def defasados():
    """Sinais de que o ESTADO ficou para trás. Zero token: só git, mtime, deploy.log e conversas do Gemini."""
    import subprocess
    gem, deps = _gemini(), _deploys()
    linhas = []
    for r in registros():
        d, p = r["d"] or {}, r["path"]
        if d.get("status") == "arquivado":
            continue
        base = _data_estado(d, p)
        corte = base.replace(hour=23, minute=59)  # "atualizado" sem hora: conta do dia seguinte em diante
        proj = d.get("projeto") or projeto_de(p)
        app = HOME / "dev" / proj if proj != "GERAL" else None
        texto = p.read_text(encoding="utf-8", errors="ignore")
        cams = {Path(c.replace("~", str(HOME), 1).rstrip(".,)")) for c in RX_CAM.findall(texto)}
        cams = {c for c in cams if _arquivo_util(c)}
        chaves = [norm(x) for x in lista(d.get("palavras")) if len(x) >= 4]
        sinais, peso = [], 0
        mexidos = sorted(str(c).replace(str(HOME), "~") for c in cams if (_mt(c) or corte) > corte)
        if mexidos:
            peso += 2
            sinais.append(f"arquivos citados mudaram: {', '.join(mexidos[:3])}{' …' if len(mexidos) > 3 else ''}")
        if app and (app / ".git").exists() and chaves:
            q = subprocess.run(["git", "-C", str(app), "log", f"--since={corte.isoformat()}", "--format=%cs\t%s"],
                               capture_output=True, text=True).stdout.splitlines()
            q = [x for x in q if any(k in norm(x) for k in chaves)]
            if q:
                peso += 1
                sinais.append(f"{len(q)} commits do assunto (último {q[0][8:10]}/{q[0][5:7]}: {q[0][11:70]})")
        if d.get("status") == "aberto":
            dp = [x for x in deps if x[1].upper() == proj.upper() and x[0] > corte]
            if dp:
                peso += 1
                sinais.append(f"{len(dp)} deploy(s) do {proj} depois (último {dp[-1][0]:%d/%m})")
        alvo = {str(p)} | {str(c) for c in cams}
        g = {c: dt for dt, c in gem if dt > corte and _arquivo_util(Path(c)) and (c in alvo or (
            app and c.startswith(str(app) + "/") and any(k in norm(c) for k in chaves)))}
        if g:
            peso += 3
            ult = max(g.values())
            nomes = ", ".join(sorted({Path(c).name for c in g})[:4])
            sinais.append(f"Gemini editou {len(g)} arquivo(s) do assunto até {ult:%d/%m}: {nomes}")
        if d.get("status") == "fechado":
            peso -= 1
        if peso > 0:
            linhas.append((peso, base, d.get("status", "?"), f"{proj}/{d.get('assunto', p.stem)}",
                           str(p).replace(str(HOME), "~"), sinais))
    linhas.sort(key=lambda x: (-x[0], x[1]))
    for peso, base, st, nome, cam, sinais in linhas:
        grau = "ALTA" if peso >= 4 else "média" if peso >= 2 else "baixa"
        print(f"[{grau}] {nome} ({st}, ESTADO de {base:%d/%m}) — {cam}")
        for s_ in sinais:
            print(f"    - {s_}")
    print(f"\n{len(linhas)} defasados de {len(registros())} ESTADO")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "gerar"
    if cmd == "busca" and len(sys.argv) > 2:
        busca(" ".join(sys.argv[2:]))
    elif cmd == "abertos":
        abertos()
    elif cmd == "frentes":
        frentes()
    elif cmd == "marcar" and len(sys.argv) > 3:
        marcar(sys.argv[2], sys.argv[3])
    elif cmd == "abertura":
        abertura()
    elif cmd == "checar":
        sys.exit(1 if checar() else 0)
    elif cmd == "defasados":
        defasados()
    elif cmd == "iniciar":
        iniciar()
    else:
        gerar()
