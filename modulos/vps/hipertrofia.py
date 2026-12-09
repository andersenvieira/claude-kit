#!/usr/bin/env python3
"""Saúde semanal da máquina: semáforo, previsão de disco, backup e top eventos. Só leitura, só stdlib.

Uso: hipertrofia.py [--seco] [--data AAAA-MM-DD] [--simula-cheio]
  --seco          imprime; não grava arquivo
  --data D        replay: calcula como se fosse D (06:40) com eventos/série do banco até lá
  --simula-cheio  força disco vermelho (teste do alerta; não grava arquivo)
Grava <docs_dir>/saude/saude-AAAA-MM-DD.md (≤30 linhas). Sai com 2 se houver vermelho (use no cron para avisar).

Fontes (todas de ~/.config/cerebro/config.json, padrão de cerebro_config.py; sem a fonte a linha diz "Não verificado"):
  painel_db  sqlite só leitura com serie(m, ts, v) (m='disco' em %) e eventos(ts, tipo, gravidade)
  hipertrofia.backup_dir  pasta com uma subpasta AAAA-MM-DD por backup (vermelho se a última tem mais de 26 h)
Este script não envia nada para fora; quem quiser alerta lê o código de saída.
"""
import argparse, os, re, shutil, sqlite3, sys
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

for _d in (Path(__file__).resolve().parent, Path.home() / ".claude/bin", Path(__file__).resolve().parents[2] / "bin"):
    if (_d / "cerebro_config.py").is_file():
        sys.path.insert(0, str(_d))
        break
from cerebro_config import config, fuso

ICONE = {"verde": "🟢", "amarelo": "🟡", "vermelho": "🔴"}
ORDEM = {"verde": 0, "amarelo": 1, "vermelho": 2}
MAX_LINHAS = 30
NV = "Não verificado"


def ro(path):
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def pior(*cores):
    return max(cores, key=lambda c: ORDEM[c])


# ---------- disco ----------
def regressao(pontos):
    """Mínimos quadrados y = a + b*x (x em dias). Devolve (b, y_fim) ou None."""
    n = len(pontos)
    mx = sum(x for x, _ in pontos) / n
    my = sum(y for _, y in pontos) / n
    sxx = sum((x - mx) ** 2 for x, _ in pontos)
    if sxx == 0:
        return None
    b = sum((x - mx) * (y - my) for x, y in pontos) / sxx
    xf = max(x for x, _ in pontos)
    return b, my + b * (xf - mx)


def disco(corte, replay, simula, painel_db):
    if simula:
        return "vermelho", "Disco: SIMULADO 97% · cheio em 5 dias (teste)", 5
    atual = None
    if not replay:
        u = shutil.disk_usage("/")
        atual = 100.0 * u.used / u.total
    pts = None
    if painel_db and os.path.isfile(painel_db):
        try:
            c = ro(painel_db)
            pts = c.execute("SELECT ts, v FROM serie WHERE m='disco' AND ts>? AND ts<=? ORDER BY ts",
                            (corte - 7 * 86400, corte)).fetchall()
            c.close()
        except sqlite3.Error:
            pts = None
    txt_atual = f"{atual:.0f}% usado" if atual is not None else "uso atual não disponível no replay"
    cor = "vermelho" if atual is not None and atual >= 90 else ("amarelo" if atual is not None and atual >= 85 else "verde")
    if pts is None:
        return cor, f"Disco: {txt_atual} · {NV} (sem série em painel_db) · rode: ls -l <painel_db do config>", None
    if len(pts) < 2 or pts[-1][0] - pts[0][0] < 2 * 86400:
        return cor, f"Disco: {txt_atual} · previsão não verificada (série tem {len(pts)} pontos, <2 dias)", None
    reg = regressao([((t - pts[0][0]) / 86400, v) for t, v in pts])
    if reg is None:
        return cor, f"Disco: {txt_atual} · previsão não verificada (série sem variação de tempo)", None
    b, fim = reg
    base = atual if atual is not None else fim
    if b <= 0.01:
        return cor, f"Disco: {txt_atual} · tendência estável/caindo ({b:+.2f} pp/dia, 7 dias)", None
    dias = (100 - base) / b
    if dias < 14:
        cor = "vermelho"
    elif dias < 45:
        cor = pior(cor, "amarelo")
    return cor, f"Disco: {txt_atual} · cresce {b:.2f} pp/dia · cheio em {dias:.0f} dias", dias


# ---------- backup ----------
def _tamanho(pasta):
    return sum(f.stat().st_size for f in Path(pasta).rglob("*") if f.is_file())


def backup_local(agora, backup_dir):
    """Última subpasta AAAA-MM-DD de backup_dir: idade (mtime) e variação de tamanho contra a anterior."""
    if not backup_dir:
        return "amarelo", [f"Backup: {NV} · defina hipertrofia.backup_dir no config"]
    try:
        pastas = sorted(p.name for p in Path(backup_dir).expanduser().iterdir()
                        if p.is_dir() and re.fullmatch(r"\d{4}-\d\d-\d\d", p.name))
    except OSError:
        return "amarelo", [f"Backup: {NV} · rode: ls {backup_dir}"]
    if not pastas:
        return "amarelo", [f"Backup: {NV} · nenhuma pasta AAAA-MM-DD em {backup_dir}"]
    base = Path(backup_dir).expanduser()
    idade = (agora.timestamp() - (base / pastas[-1]).stat().st_mtime) / 3600
    cor = "vermelho" if idade > 26 else "verde"
    linhas = [f"Backup: {pastas[-1]} · {idade:.1f} h atrás"]
    if len(pastas) >= 2:
        try:
            ant, atu = _tamanho(base / pastas[-2]), _tamanho(base / pastas[-1])
        except OSError:
            ant = atu = 0
        if ant:
            var = 100.0 * (atu - ant) / ant
            if abs(var) > 30:
                cor = pior(cor, "amarelo")
            linhas.append(f"  tamanho {atu / 1e9:.2f} GB ({var:+.1f}% vs {pastas[-2]})")
    return cor, linhas


# ---------- eventos ----------
def eventos(corte, painel_db):
    if not painel_db or not os.path.isfile(painel_db):
        return "amarelo", [f"Eventos: {NV} · painel_db ausente (rode: ls -l <painel_db do config>)"]
    try:
        c = ro(painel_db)
        rows = c.execute("SELECT tipo, gravidade FROM eventos WHERE ts>? AND ts<=?",
                         (corte - 7 * 86400, corte)).fetchall()
        c.close()
    except sqlite3.Error:
        return "amarelo", [f"Eventos: {NV} · painel_db ilegível"]
    if not rows:
        return "verde", ["Eventos 7 dias: nenhum registrado"]
    top = Counter(t or "?" for t, _ in rows).most_common(5)
    verm = sum(1 for _, g in rows if g == "vermelho")
    linhas = [f"Eventos 7 dias: {len(rows)} ({verm} vermelhos). Top 5:"]
    linhas += [f"  {i}. {t}: {n}" for i, (t, n) in enumerate(top, 1)]
    return ("amarelo" if verm >= 10 else "verde"), linhas


# ---------- relatório ----------
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seco", action="store_true")
    ap.add_argument("--data")
    ap.add_argument("--simula-cheio", action="store_true")
    a = ap.parse_args(argv)

    cfg = config()
    tz = fuso()
    replay = a.data is not None
    if replay:
        dia = datetime.strptime(a.data, "%Y-%m-%d").date()
        agora = datetime(dia.year, dia.month, dia.day, 6, 40, tzinfo=tz)
    else:
        agora = datetime.now(tz)
        dia = agora.date()
    corte = int(agora.timestamp())
    painel_db = cfg.get("painel_db") or ""
    backup_dir = (cfg.get("hipertrofia") or {}).get("backup_dir", "")

    c_disco, l_disco, _ = disco(corte, replay, a.simula_cheio, painel_db)
    if replay:
        c_bkp, l_bkp = "amarelo", [f"Backup: {NV} no replay · rode: ls {backup_dir or '<backup_dir>'}"]
    else:
        c_bkp, l_bkp = backup_local(agora, backup_dir)
    c_ev, l_ev = eventos(corte, painel_db)
    geral = pior(c_disco, c_bkp, c_ev)

    linhas = [f"# Saúde da máquina {dia}{' (replay)' if replay else ''} — {ICONE[geral]} {geral}", "",
              f"{ICONE[c_disco]} {l_disco}", f"{ICONE[c_bkp]} {l_bkp[0]}", *l_bkp[1:],
              f"{ICONE[c_ev]} {l_ev[0]}", *l_ev[1:]]
    if len(linhas) > MAX_LINHAS:
        linhas = linhas[:MAX_LINHAS - 1] + ["(cortado em 30 linhas)"]
    texto = "\n".join(linhas) + "\n"
    print(texto, end="")
    if not a.seco and not a.simula_cheio:
        saida = Path(cfg["docs_dir"]).expanduser() / "saude"
        saida.mkdir(parents=True, exist_ok=True)
        (saida / f"saude-{dia}.md").write_text(texto, encoding="utf-8")
    return 2 if "vermelho" in (c_disco, c_bkp, c_ev) else 0


if __name__ == "__main__":
    sys.exit(main())
