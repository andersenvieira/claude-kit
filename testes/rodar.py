#!/usr/bin/env python3
"""Roda todos os testes do kit e mostra um placar. Uso: python3 testes/rodar.py"""
import subprocess, sys
from pathlib import Path

T = Path(__file__).resolve().parent
testes = sorted(T.glob("teste-*.py")) + sorted(T.glob("teste-*.sh"))
falhou = []
for t in testes:
    cmd = ["bash", str(t)] if t.suffix == ".sh" else [sys.executable, str(t)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    fim = (r.stdout + r.stderr).strip().splitlines()[-1:] or [""]
    print(f"{'OK  ' if r.returncode == 0 else 'FALHOU'} {t.name}: {fim[0]}")
    if r.returncode:
        falhou.append(t.name)
print(f"\n{len(testes) - len(falhou)}/{len(testes)} arquivos de teste passaram")
sys.exit(1 if falhou else 0)
