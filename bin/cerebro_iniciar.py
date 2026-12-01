"""`cerebro.py iniciar`: detecta esta máquina, mostra a proposta e grava o config.json.

Detecta (somente leitura):
  www          pasta-mãe dos `root` do nginx que reúne mais sites (ex.: /var/www/meusite)
  proxy_portas proxy_pass para porta local → nome tirado do server_name
  projetos     pastas com .git em ~/dev (informativo: o grafo já varre ~/dev)
Valores já gravados sempre são mantidos; a detecção só preenche o que falta.
"""
import json
import re
import shutil
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
try:
    from zoneinfo import ZoneInfo  # Python 3.9+
except ImportError:  # 3.7/3.8: sem validação do fuso
    ZoneInfo = None

from cerebro_config import caminho_config, config

NGINX_PADRAO = [("/etc/nginx/conf.d", "*.conf"), ("/etc/nginx/sites-enabled", "*")]


def _arquivos_nginx(fontes=None):
    for pasta, padrao in fontes or NGINX_PADRAO:
        p = Path(pasta)
        if p.is_dir():
            yield from sorted(a for a in p.glob(padrao) if a.is_file())


def detectar(home=None, nginx_fontes=None):
    home = Path(home or Path.home())
    roots, portas = [], {}
    for arq in _arquivos_nginx(nginx_fontes):
        try:
            txt = arq.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        sn = re.search(r"server_name\s+([^;]+);", txt)
        nome = next((s for s in (sn.group(1).split() if sn else []) if s != "_" and not s.startswith("~")), arq.stem)
        for m in re.finditer(r"\broot\s+([^;\s]+)\s*;", txt):
            roots.append(Path(m.group(1).rstrip("/")))
        for m in re.finditer(r"proxy_pass\s+https?://(?:127\.0\.0\.1|localhost|\[::1\]):(\d+)", txt):
            portas.setdefault(m.group(1), nome.split(".")[0])

    # pasta-mãe com mais subpastas distintas no caminho dos roots (empate: a mais funda)
    filhos = defaultdict(set)
    for r in roots:
        partes = r.parts
        for i in range(2, len(partes) - 1):  # ignora "/" e "/var"-nível
            filhos[Path(*partes[:i + 1])].add(partes[i + 1])
    candidatas = [(len(f), len(p.parts), p) for p, f in filhos.items() if len(f) >= 2]
    www = str(max(candidatas)[2]) if candidatas else ""

    dev = home / "dev"
    projetos = sorted(p.name for p in dev.iterdir() if (p / ".git").exists()) if dev.is_dir() else []
    return {"www": www, "proxy_portas": portas}, projetos


def cmd_iniciar(a):
    fuso = getattr(a, "fuso", None)
    if fuso and ZoneInfo:
        try:
            ZoneInfo(fuso)
        except Exception:
            print(f"Fuso inválido: {fuso!r} (use um nome IANA, ex.: America/Sao_Paulo). Nada gravado.")
            return 2
    alvo = caminho_config()
    atual = config()
    detectado, projetos = detectar()
    novo = dict(atual)
    # o que já está gravado vale mais: a detecção só preenche vazios e acrescenta portas novas
    if not novo.get("www"):
        novo["www"] = detectado["www"]
    novo["proxy_portas"] = {**detectado["proxy_portas"], **(atual.get("proxy_portas") or {})}

    if fuso:
        novo["fuso"] = fuso
    if getattr(a, "aprovador", None):
        novo["aprovador"] = a.aprovador

    print(f"Config: {alvo}{' (já existe: será guardado .bak)' if alvo.exists() else ''}")
    print(json.dumps(novo, indent=2, ensure_ascii=False))
    print(f"Projetos com git em ~/dev: {len(projetos)}" + (f" ({', '.join(projetos[:8])}{'…' if len(projetos) > 8 else ''})" if projetos else ""))
    if not getattr(a, "sim", False):
        if not sys.stdin.isatty():
            print("Sem terminal para confirmar: rode de novo com --sim.")
            return 1
        if input("Gravar? [s/N] ").strip().lower() not in ("s", "sim", "y"):
            print("Nada gravado.")
            return 1

    alvo.parent.mkdir(parents=True, exist_ok=True)
    if alvo.exists():
        shutil.copy2(alvo, alvo.with_suffix(".json.bak"))
    alvo.write_text(json.dumps(novo, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("Gravado. Montando o grafo…", flush=True)
    # processo novo: os módulos do grafo leem o config na importação
    return subprocess.run([sys.executable, str(Path(__file__).with_name("cerebro.py")), "inventario"]).returncode
