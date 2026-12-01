#!/usr/bin/env python3
"""Teste do cérebro do kit: (a) varredura contra dado da máquina de origem; (b) primeiro uso numa HOME vazia.
Uso: python3 teste-kit-cerebro.py   (rode antes de todo push: o kit é público)"""
import json, os, re, subprocess, sys, tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
ok = total = 0

def caso(nome, cond, extra=""):
    global ok, total
    total += 1; ok += bool(cond)
    print(("PASS" if cond else "FAIL") + " - " + nome + ("" if cond else f"  {extra}"))

# (a) varredura. Os termos sensíveis NÃO ficam aqui (o kit é público): vêm de uma lista local,
#     ~/.config/cerebro/proibidos.txt (um termo por linha) ou CEREBRO_PROIBIDOS. Em todo o kit:
#     usuário desta máquina, IP público, e-mail. Nos bin/cerebro*.py: também os termos da lista local.
import getpass
lista = Path(os.environ.get("CEREBRO_PROIBIDOS") or Path.home() / ".config/cerebro/proibidos.txt")
termos = [t.strip() for t in lista.read_text(encoding="utf-8").splitlines() if t.strip() and not t.startswith("#")] \
    if lista.is_file() else []
usuario = getpass.getuser()
TUDO = re.compile(r"/home/" + re.escape(usuario) + r"\b|[\w.+-]+@(?!example\.|anthropic\.com)[\w-]+\.[a-z.]{2,}", re.I)
CEREBRO = re.compile("|".join(re.escape(t) for t in termos), re.I) if termos else None
if not termos:
    print(f"AVISO - sem lista local ({lista}): só a varredura genérica")
IPV4 = re.compile(r"\b(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})\b")

def ip_publico(m):
    a, b = int(m.group(1)), int(m.group(2))
    if a in (0, 10, 127) or a > 255 or (a == 192 and b == 168) or (a == 172 and 16 <= b <= 31):
        return False
    return not m.group(0).startswith("1.0.")  # versões tipo 1.0.0.1 não contam

achados = []
for arq in sorted(KIT.rglob("*")):
    if not arq.is_file() or ".git" in arq.parts or "__pycache__" in arq.parts or arq.name == Path(__file__).name:
        continue
    try:
        txt = arq.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        continue
    rel = arq.relative_to(KIT)
    for n, linha in enumerate(txt.splitlines(), 1):
        if TUDO.search(linha) or any(ip_publico(m) for m in IPV4.finditer(linha)) or \
                (CEREBRO and rel.parts[0] == "bin" and rel.name.startswith("cerebro") and CEREBRO.search(linha)):
            achados.append(f"{rel}:{n}: {linha.strip()[:90]}")
caso("varredura: nenhum dado da máquina de origem", not achados, "\n    " + "\n    ".join(achados[:20]))

proibidos = [p for p in ("painel.db", "grafo.json", "kanban.json", "config.json") if list(KIT.rglob(p))]
caso("nenhum banco/grafo/config no kit", not proibidos, str(proibidos))

# (b) primeiro uso: HOME vazia, sem config e sem painel.db
with tempfile.TemporaryDirectory() as h:
    home = Path(h)
    (home / "dev/proj-teste/.git").mkdir(parents=True)
    env = {k: v for k, v in os.environ.items() if k != "CEREBRO_CONFIG"}
    env.update(HOME=str(home), USERPROFILE=str(home))
    def roda(*args):
        r = subprocess.run([sys.executable, str(KIT / "bin/cerebro.py"), *args], capture_output=True,
                           text=True, env=env, timeout=120, cwd=str(home))
        return r.returncode, r.stdout + r.stderr
    rc, out = roda("iniciar")
    caso("iniciar sem terminal e sem --sim não grava", rc == 1 and not (home / ".config/cerebro/config.json").exists(), out[-300:])
    rc, out = roda("iniciar", "--sim")
    caso("iniciar --sim grava config e monta o grafo", rc == 0 and (home / ".config/cerebro/config.json").is_file()
         and (home / "docs/cerebro/grafo.json").is_file(), out[-300:])
    rc, out = roda("busca", "proj-teste")
    caso("busca acha projeto de ~/dev", rc == 0 and "dev:proj-teste" in out, out[-300:])
    rc, out = roda("iniciar", "--sim")
    caso("iniciar de novo guarda .bak", rc == 0 and (home / ".config/cerebro/config.json.bak").is_file(), out[-300:])
    cfg = home / ".config/cerebro/config.json"
    rc, out = roda("iniciar", "--sim", "--fuso", "America/Sao_Paulo", "--aprovador", "fulano")
    c = json.loads(cfg.read_text()) if cfg.is_file() else {}
    caso("iniciar --fuso --aprovador preenchem a config", rc == 0 and c.get("fuso") == "America/Sao_Paulo"
         and c.get("aprovador") == "fulano", out[-300:])
    cfg.unlink(); cfg.with_suffix(".json.bak").unlink()
    rc, out = roda("iniciar", "--sim", "--fuso", "Nao/Existe")
    caso("--fuso inválido sai com erro e não grava", rc != 0 and not cfg.exists(), out[-300:])

print(f"\n{ok}/{total} passaram")
sys.exit(0 if ok == total else 1)
