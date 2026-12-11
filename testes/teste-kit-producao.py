#!/usr/bin/env python3
"""Teste do hook guarda-producao: pergunta antes de gravar na pasta de produção, deixa ler e publicar.
Uso: python3 testes/teste-kit-producao.py"""
import json, os, subprocess, sys, tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
G = KIT / "hooks/guarda-producao.py"
ok = total = 0


def caso(nome, cond, extra=""):
    global ok, total
    total += 1; ok += bool(cond)
    print(("PASS" if cond else "FAIL") + " - " + nome + ("" if cond else f"  {extra}"))


with tempfile.TemporaryDirectory() as h:
    home = Path(h)
    www = home / "www"; (www / "site/app").mkdir(parents=True)
    dev = home / "dev/site"; dev.mkdir(parents=True)
    cfg = home / "kit.json"
    cfg.write_text(json.dumps({"dev": str(home / "dev"), "prod": str(www)}), encoding="utf-8")
    env = dict(os.environ, HOME=str(home), KIT_CONFIG=str(cfg), PYTHONIOENCODING="cp1252")

    def roda(entrada, cwd=dev):
        entrada.setdefault("cwd", str(cwd))
        r = subprocess.run([sys.executable, str(G)], input=json.dumps(entrada).encode(), capture_output=True,
                           env=env, cwd=str(cwd), timeout=20)
        return r.returncode, r.stdout.decode("utf-8", "replace")

    def bash(cmd, cwd=dev):
        return roda({"tool_name": "Bash", "tool_input": {"command": cmd}}, cwd)

    P = str(www / "site")
    perguntam = [f"rm -rf {P}/storage", f"cp -r {dev}/* {P}/", f"rsync -a --delete {dev}/ {P}/",
                 f"sed -i 's/a/b/' {P}/app/x.php", f"echo x > {P}/app/x.php", f"echo x | tee {P}/.env",
                 f"cd {P} && git pull", f"cd {P} && php artisan migrate --force", f"chmod -R 777 {P}",
                 f"cd {P} && composer install", f"git -C {P} checkout main"]
    for c in perguntam:
        cod, out = bash(c)
        caso(f"pergunta: {c[:60]}", cod == 0 and '"ask"' in out, out)
    passam = [f"cat {P}/app/x.php", f"tail -n 50 {P}/storage/logs/laravel.log", f"grep -rn foo {P}/app",
              f"git -C {P} status", f"cd {P} && git log -3", f"cd {P} && php artisan route:list",
              f"ls -la {P} 2>/dev/null", f"{home}/bin/deploy.sh site", "deploy.sh site",
              f"cp -r {dev}/a {dev}/b", "rm -rf node_modules", f"echo x > {dev}/a.txt"]
    for c in passam:
        cod, out = bash(c)
        caso(f"passa: {c[:60]}", cod == 0 and out == "", out)
    cod, out = bash("rm -rf storage/cache", cwd=www / "site")
    caso("sessão aberta na produção: rm relativo pergunta", '"ask"' in out, out)
    cod, out = bash("ls storage", cwd=www / "site")
    caso("sessão aberta na produção: ls passa", out == "", out)
    for ferr in ("Edit", "Write", "MultiEdit"):
        cod, out = roda({"tool_name": ferr, "tool_input": {"file_path": f"{P}/app/x.php"}})
        caso(f"{ferr} na produção pergunta", '"ask"' in out, out)
    cod, out = roda({"tool_name": "Write", "tool_input": {"file_path": f"{dev}/app/x.php"}})
    caso("Write no dev passa", out == "", out)
    cod, out = roda({"tool_name": "Edit", "tool_input": {"file_path": f"{www}/../www/site/x.php"}})
    caso("caminho com .. que cai na produção pergunta", '"ask"' in out, out)
    cfg.write_text(json.dumps({"dev": str(home / "dev"), "prod": ""}), encoding="utf-8")
    cod, out = bash(f"rm -rf {P}/storage")
    caso("sem prod no config: hook calado", cod == 0 and out == "", out)
    r = subprocess.run([sys.executable, str(G)], input=b"lixo", capture_output=True, env=env, timeout=20)
    caso("entrada inválida: sai calado com código 0", r.returncode == 0 and r.stdout == b"", r.stdout)

print(f"{ok}/{total}")
sys.exit(0 if ok == total else 1)
