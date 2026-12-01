#!/usr/bin/env python3
"""Cérebro da VPS — Custo: soma de tokens dos transcripts, registro diário, amostra e calibração.
Ver cerebro.py para a CLI completa."""
import json
import os
import shutil
from collections import defaultdict
from datetime import datetime, timedelta, date
from pathlib import Path

from cerebro_config import config, fuso

FUSO = fuso()
PROJETOS = Path.home() / ".claude/projects"
_CFG = config()
DIR = Path(_CFG["docs_dir"]).expanduser()
MEDIDAS = DIR / "medidas.md"
CALIB = DIR / "calibracao.jsonl"

# US$ por milhão de tokens de entrada (preço de lista da API). Saída = 5x, escrita de cache
# 5 min = 1,25x, 1 h = 2x, leitura de cache = 0,1x. Conferir quando a tabela da Anthropic mudar.
PRECO = {"opus": 5.0, "fable": 5.0, "sonnet": 3.0, "haiku": 1.0}


def familia(modelo):
    for f in PRECO:
        if f in modelo:
            return f
    return "opus"  # desconhecido: conta como o mais caro, para não subestimar


def peso(modelo, u):
    p = PRECO[familia(modelo)] / 1e6
    cc = u.get("cache_creation") or {}
    c1h = cc.get("ephemeral_1h_input_tokens", 0)
    c5m = u.get("cache_creation_input_tokens", 0) - c1h
    return p * (u.get("input_tokens", 0) + 5 * u.get("output_tokens", 0)
                + 1.25 * c5m + 2 * c1h + 0.1 * u.get("cache_read_input_tokens", 0))


def respostas(de, ate):
    """Uma entrada por resposta (o jsonl repete a mesma resposta em várias linhas)."""
    vistos = {}
    t_min = datetime.combine(de, datetime.min.time(), FUSO).timestamp()
    for arq in PROJETOS.rglob("*.jsonl"):
        try:
            if arq.stat().st_mtime < t_min:
                continue
            linhas = arq.open(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        pasta = arq.relative_to(PROJETOS).parts[0]
        with linhas:
            for linha in linhas:
                if '"usage"' not in linha:
                    continue
                try:
                    d = json.loads(linha)
                except Exception:
                    continue
                m = d.get("message") or {}
                u, modelo = m.get("usage"), m.get("model") or ""
                if not u or not modelo or modelo.startswith("<"):
                    continue
                try:
                    dia = datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00")).astimezone(FUSO).date()
                except Exception:
                    continue
                if not (de <= dia <= ate):
                    continue
                chave = m.get("id") or d.get("requestId") or d.get("uuid")
                vistos[chave] = {
                    "dia": dia, "modelo": modelo, "pasta": pasta,
                    "sessao": d.get("sessionId", "?"), "agente": bool(d.get("isSidechain")) or "subagents" in arq.parts,
                    "ent": u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0),
                    "cache": u.get("cache_read_input_tokens", 0), "sai": u.get("output_tokens", 0),
                    "peso": peso(modelo, u),
                }
    return list(vistos.values())


def somar(rs, chave):
    t = defaultdict(lambda: {"n": 0, "ent": 0, "cache": 0, "sai": 0, "peso": 0.0})
    for r in rs:
        k = chave(r)
        for c in ("ent", "cache", "sai", "peso"):
            t[k][c] += r[c]
        t[k]["n"] += 1
    return sorted(t.items(), key=lambda kv: -kv[1]["peso"])


def k(n):
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}k"


def tabela(titulo, itens, total, top=None):
    print(f"\n{titulo}")
    for nome, v in itens[:top]:
        pct = 100 * v["peso"] / total if total else 0
        print(f"  {pct:5.1f}%  {v['peso']:8.2f}  resp {v['n']:5d}  ent {k(v['ent']):>6}  cache {k(v['cache']):>6}  "
              f"saída {k(v['sai']):>6}  {nome}")


def periodo(a):
    hoje = datetime.now(FUSO).date()
    if a.semana:
        ano, sem = a.semana.split("-")
        de = date.fromisocalendar(int(ano), int(sem), 1)
        return de, de + timedelta(days=6)
    if a.de:
        return date.fromisoformat(a.de), date.fromisoformat(a.ate) if a.ate else hoje
    return hoje - timedelta(days=a.dias - 1), hoje


def cmd_custo(a):
    de, ate = periodo(a)
    rs = respostas(de, ate)
    total = sum(r["peso"] for r in rs)
    print(f"Custo {de:%d/%m}–{ate:%d/%m}: peso {total:.2f} (US$ equiv. API) · {len(rs)} respostas")
    calib = taxa()
    if calib:
        print(f"  ≈ {total / calib:.0f}% da cota semanal (calibração: {calib:.2f} por 1%)")
    tabela("Por modelo", somar(rs, lambda r: r["modelo"]), total)
    tabela("Conversa principal × agentes", somar(rs, lambda r: "agentes" if r["agente"] else "principal"), total)
    tabela("Por dia", sorted(somar(rs, lambda r: str(r["dia"]))), total)
    tabela("Por pasta", somar(rs, lambda r: r["pasta"][:60]), total, a.top)
    tabela("Conversas mais caras", somar(rs, lambda r: f"{r['sessao'][:8]} {r['pasta'][-30:]}"), total, a.top)


def uso_semana():
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("fiscal", Path.home() / ".claude/hooks/fiscal-economia.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.uso_da_conta()
    except Exception:
        return None


def taxa():
    """Peso por 1% da semana: inclinação entre amostras da mesma semana de cota."""
    try:
        am = [json.loads(l) for l in CALIB.read_text().splitlines() if l.strip()]
    except OSError:
        return None
    # mesmo dia (o peso do dia só cresce) e a semana subiu ≥2 pontos (o "sem %" vem arredondado)
    pares = [(b["peso_dia"] - a["peso_dia"]) / (b["sem"] - a["sem"])
             for a, b in zip(am, am[1:]) if a["dia"] == b["dia"] and b["sem"] - a["sem"] >= 2]
    return sorted(pares)[len(pares) // 2] if pares else None


def cmd_registrar(a):
    DIR.mkdir(parents=True, exist_ok=True)
    hoje = datetime.now(FUSO).date()
    ontem = hoje - timedelta(days=1)
    rs = respostas(ontem, ontem)
    total = sum(r["peso"] for r in rs)
    mods = ", ".join(f"{n} {100 * v['peso'] / total:.0f}%" for n, v in somar(rs, lambda r: familia(r["modelo"]))) if total else "-"
    ag = sum(r["peso"] for r in rs if r["agente"])
    if not MEDIDAS.exists():
        MEDIDAS.write_text("# Medidas de custo e alertas falsos (cerebro.py registrar, diário)\n\n"
                           "Peso = US$ equivalente de API; % semana = /usage na hora do registro; falsos = alertas ignorados no painel.\n\n"
                           "| dia | respostas | peso | agentes | modelos | sem % | falsos | CVR→ação |\n|---|---|---|---|---|---|---|---|\n")
    uso = uso_semana()
    sem = f"{uso['sem']:.0f}" if uso else "?"

    # Contagem de decisões ignoradas ontem (alertas falsos, T3.5)
    ign_ontem = 0
    db_painel = Path(os.environ.get("PAINEL_DB") or config()["painel_db"])
    if db_painel.exists():
        try:
            import sqlite3
            with sqlite3.connect(f"file:{db_painel}?mode=ro", uri=True) as db_p:
                t_ini = int(datetime(ontem.year, ontem.month, ontem.day, tzinfo=FUSO).timestamp())
                t_fim = t_ini + 86400
                row_ign = db_p.execute(
                    "SELECT COUNT(*) FROM decisoes WHERE status='ignorada' AND ts >= ? AND ts < ?",
                    (t_ini, t_fim)
                ).fetchone()
                if row_ign:
                    ign_ontem = row_ign[0]
        except Exception:
            pass

    # CVR que viraram ação: das decisões (CVR) abertas ontem, quantas receberam ação real
    # (status 'bloqueado' ou 'analisar' — ver processa_acao_decisao em coletor.py). 'ignorada' e
    # 'silenciada' não contam como ação; 'resolvida' é o coletor revalidando sozinho, não uma decisão tomada.
    cvr_total = cvr_acao = 0
    if db_painel.exists():
        try:
            import sqlite3
            with sqlite3.connect(f"file:{db_painel}?mode=ro", uri=True) as db_p:
                t_ini = int(datetime(ontem.year, ontem.month, ontem.day, tzinfo=FUSO).timestamp())
                t_fim = t_ini + 86400
                linhas_cvr = db_p.execute(
                    "SELECT status FROM decisoes WHERE ts >= ? AND ts < ?", (t_ini, t_fim)
                ).fetchall()
                cvr_total = len(linhas_cvr)
                cvr_acao = sum(1 for (st,) in linhas_cvr if st in ("bloqueado", "analisar"))
        except Exception:
            pass
    cvr_txt = (f"{cvr_acao}/{cvr_total} ({100 * cvr_acao / cvr_total:.0f}%)" if cvr_total
               else "sem CVR no período")

    with MEDIDAS.open("a") as f:
        f.write(f"| {ontem:%d/%m} | {len(rs)} | {total:.2f} | {100 * ag / total if total else 0:.0f}% | {mods} | {sem} | {ign_ontem} | {cvr_txt} |\n")
    print(f"registrado {ontem:%d/%m}: peso {total:.2f}, sem {sem}%, falsos {ign_ontem}, CVR→ação {cvr_txt}")
    # Grafo diário sem mexer no cron: uma falha aqui nunca derruba o registro.
    try:
        import cerebro_grafo
        cerebro_grafo.cmd_inventario(a)  # imprime "inventário: N nós, ..."
    except Exception as e:
        print(f"inventário falhou: {type(e).__name__}")


def cmd_amostra(a):
    """Peso de hoje até agora × "sem %" do /usage. De hora em hora pelo cron."""
    uso = uso_semana()
    if not uso:
        return
    DIR.mkdir(parents=True, exist_ok=True)
    hoje = datetime.now(FUSO).date()
    p = sum(r["peso"] for r in respostas(hoje, hoje))
    with CALIB.open("a") as f:
        f.write(json.dumps({"t": datetime.now(FUSO).isoformat(timespec="minutes"), "dia": str(hoje),
                            "peso_dia": round(p, 3), "sem": uso["sem"]}) + "\n")


def cmd_calibrar(a):
    t = taxa()
    print(f"{t:.2f} de peso por 1% da semana" if t else "amostras insuficientes (precisa de 2 amostras no mesmo dia com +2% na semana)")


def status_ia(home=None, bin_claude=None):
    """Uma linha por IA instalada, sem chamar API — só leitura de arquivo local.

    home: raiz para ~/.claude e ~/.gemini (Path.home() por padrão; testes passam um tmpdir).
    bin_claude: None = checa de verdade `which claude`; True/False força (testes)."""
    home = Path(home) if home else Path.home()
    if bin_claude is None:
        bin_claude = shutil.which("claude") is not None
    linhas = []
    if bin_claude or (home / ".claude").exists():
        txt = "Claude — indisponível (sem uso.json)"
        try:
            uso = json.loads((home / ".claude/fiscal-estado/uso.json").read_text())
            txt = f"Claude — 5h {uso['h5']:.0f}% · semana {uso['sem']:.0f}%"
        except Exception:
            pass
        linhas.append(txt)
    if (home / ".gemini/antigravity-cli").exists():
        brain = home / ".gemini/antigravity/brain"
        try:
            dt = datetime.fromtimestamp(brain.stat().st_mtime).strftime("%d/%m")
            linhas.append(f"Gemini — disponível · última conversa {dt}")
        except OSError:
            linhas.append("Gemini — disponível")
    return linhas


def franquia_alta(home=None):
    """Texto curto se alguma franquia do Claude estiver ≥90% (uso.json local), senão None.
    Usado por mapa.py abertura para avisar que dá para seguir no Gemini."""
    home = Path(home) if home else Path.home()
    try:
        uso = json.loads((home / ".claude/fiscal-estado/uso.json").read_text())
    except Exception:
        return None
    altas = [(nome, uso[chave]) for nome, chave in (("5h", "h5"), ("semana", "sem")) if uso.get(chave, 0) >= 90]
    if not altas:
        return None
    nome, pct = max(altas, key=lambda x: x[1])
    return f"Claude {pct:.0f}% ({nome}) → pode seguir no Gemini"


def cmd_ia(a):
    linhas = status_ia()
    print("\n".join(linhas) if linhas else "nenhuma IA detectada (nem Claude nem Gemini/Antigravity)")
