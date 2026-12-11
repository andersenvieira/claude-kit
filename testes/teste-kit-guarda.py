#!/usr/bin/env python3
"""Teste do hook guarda-fluxo com repositórios git de teste. Uso: python3 testes/teste-kit-guarda.py"""
import json, subprocess, sys, tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
H = KIT / "hooks/guarda-fluxo.py"
ok = total = 0

def caso(nome, cond, extra=""):
    global ok, total
    total += 1; ok += bool(cond)
    print(("PASS" if cond else "FAIL") + " - " + nome + ("" if cond else f"  {extra}"))

def roda(cmd, cwd, tool="Bash"):
    r = subprocess.run([sys.executable, str(H)], input=json.dumps({"tool_name": tool, "tool_input": {"command": cmd}, "cwd": str(cwd)}),
                       capture_output=True, text=True, timeout=20)
    return r.returncode, r.stdout

def repo(pasta, branch):
    subprocess.run(["git", "init", "-q", "-b", branch, str(pasta)], check=True)

with tempfile.TemporaryDirectory() as t:
    main_repo, feat_repo = Path(t) / "a", Path(t) / "b"
    repo(main_repo, "main"); repo(feat_repo, "main")
    subprocess.run(["git", "-C", str(feat_repo), "checkout", "-q", "-b", "feat/x"], check=True)
    nega = lambda out: '"deny"' in out
    for cmd in ["git commit -m x", "git add . && git commit -m x", "git push", "git push origin main",
                "git push -u origin main", "git push origin HEAD:main", f"git -C {main_repo} commit -m x"]:
        cod, out = roda(cmd, main_repo)
        caso(f"barra no main: {cmd}", cod == 0 and nega(out), out)
    for cmd in ["git push origin main", "git push origin feat/x:main"]:
        cod, out = roda(cmd, feat_repo)
        caso(f"barra push para main a partir de branch: {cmd}", cod == 0 and nega(out), out)
    for cmd in ["git commit -m x", "git push -u origin feat/x", "git push", "git status", "git log main..feat/x",
                "git checkout main", "git merge main", "GUARDA_FLUXO=off git push origin main"]:
        cod, out = roda(cmd, feat_repo)
        caso(f"deixa passar: {cmd}", cod == 0 and out == "", out)
    cod, out = roda("git commit -m x", main_repo, tool="Read")
    caso("ignora ferramenta que não é Bash", cod == 0 and out == "", out)
    cod, out = roda("git commit -m x", Path(t))
    caso("fora de repositório git não barra", cod == 0 and out == "", out)

print(f"{ok}/{total}")
sys.exit(0 if ok == total else 1)
