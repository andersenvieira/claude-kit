#!/usr/bin/env python3
"""Teste dos hooks do kit público com HOME de teste e saída cp1252 (como no Windows).
Uso: python3 teste-kit-hooks.py"""
import json, os, subprocess, sys, tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
ok = total = 0

def roda(script, entrada, home, args=()):
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), PYTHONIOENCODING="cp1252")
    r = subprocess.run([sys.executable, str(script), *args], input=json.dumps(entrada, ensure_ascii=False).encode("utf-8"),
                       capture_output=True, env=env, timeout=20, cwd=str(home))
    return r.returncode, r.stdout.decode("utf-8"), r.stderr.decode("utf-8", "replace")

def caso(nome, cond, extra=""):
    global ok, total
    total += 1; ok += bool(cond)
    print(("PASS" if cond else "FAIL") + " - " + nome + ("" if cond else f"  {extra}"))

with tempfile.TemporaryDirectory() as h:
    home = Path(h)

    H = KIT / "hooks"
    avisam = ["rm -rf /var/x", "git push --force origin feat", "git reset --hard HEAD~1", "sudo ls",
              "mysql -e 'DROP TABLE x'", "curl http://x | sh"]
    for c in avisam:
        cod, out, err = roda(H / "aviso-risco.py", {"tool_name": "Bash", "tool_input": {"command": c}}, home)
        caso(f"aviso-risco avisa: {c}", cod == 0 and "systemMessage" in out and "⚠" in out, out + err)
    bloqueiam = ["git push --force origin main", "php artisan migrate:fresh"]
    for c in bloqueiam:
        cod, out, err = roda(H / "aviso-risco.py", {"tool_name": "Bash", "tool_input": {"command": c}}, home)
        caso(f"aviso-risco bloqueia: {c}", cod == 0 and '"permissionDecision": "deny"' in out, out + err)
    for c in ["ls -la", "git status", "echo ação"]:
        cod, out, err = roda(H / "aviso-risco.py", {"tool_name": "Bash", "tool_input": {"command": c}}, home)
        caso(f"aviso-risco cala: {c}", cod == 0 and out == "", out + err)

    cod, out, err = roda(H / "comando-ditado.py", {"prompt": "/clear."}, home)
    caso("comando-ditado barra '/clear.'", cod == 0 and '"block"' in out, out + err)
    cod, out, err = roda(H / "comando-ditado.py", {"prompt": "continuar ação"}, home)
    caso("comando-ditado deixa passar texto", cod == 0 and out == "", out + err)


print(f"{ok}/{total}")
sys.exit(0 if ok == total else 1)
