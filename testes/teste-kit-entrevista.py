#!/usr/bin/env python3
"""Teste da entrevista do 1º uso: o LEIA-PRIMEIRO tem a seção 3a completa e a exceção da regra.
Uso: python3 teste-kit-entrevista.py"""
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
leia = (KIT / "LEIA-PRIMEIRO.md").read_text(encoding="utf-8")
pref = (KIT / "nucleo/preferencias-claude-ai.md").read_text(encoding="utf-8")
nucleo = (KIT / "nucleo/CLAUDE.md").read_text(encoding="utf-8")
ok = total = 0

def caso(nome, cond):
    global ok, total
    total += 1; ok += bool(cond)
    print(("PASS" if cond else "FAIL") + " - " + nome)

secao = leia.split("## 3a. Entrevista do 1º uso", 1)[-1].split("\n## 4.", 1)[0] if "## 3a." in leia else ""
caso("seção 3a existe", bool(secao))
for campo in ["Nome", "Fuso", "Aprovador", "Estilo", "Uso da máquina", "Pasta do dev", "Produção", "Módulos"]:
    caso(f"campo {campo}", f"**{campo}" in secao)
caso("diz quando rodar e como pular", "kit-versao" in secao and "pular" in secao)
caso("frase 'refaça a entrevista'", "refaça a entrevista" in secao and "refaça a entrevista" in nucleo)
caso("regra do §2 tem a exceção", "Única exceção: a entrevista da seção 3a" in leia)
caso("ordem chama a entrevista antes de gravar", "entrevista da seção 3a" in leia.split("## 3. Ordem", 1)[1])
caso("iniciar recebe --fuso e --aprovador", "--fuso <fuso> --aprovador <nome>" in leia)
caso("nunca grava no repositório", "nunca no repositório" in secao)
caso("bloco Sobre mim nas preferências", "Sobre mim" in pref and "<nome>" in pref)

print(f"\n{ok}/{total} passaram")
raise SystemExit(0 if ok == total else 1)
