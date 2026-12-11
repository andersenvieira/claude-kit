#!/usr/bin/env python3
"""Stop: ao fim de cada resposta, num projeto com docs/situacao.md, confere duas coisas:
1. o código mudou depois da última atualização da situação (índice ou frente)?
2. os arquivos de situação mexidos agora estão no padrão (frente renomeada, documento novo sem registro,
   campo errado)? Pendência antiga em arquivo não mexido fica para o `kit conferir`.
Se algo faltar, pede ao Claude uma rodada para acertar (uma vez só: não entra em laço).
Projeto sem docs/situacao.md: não faz nada."""
import json
import subprocess
import sys
import time
from pathlib import Path

for _f in (sys.stdin, sys.stdout):
    try:
        _f.reconfigure(encoding="utf-8")
    except Exception:
        pass

KIT = Path(__file__).resolve().parent.parent / "kit"
sys.path.insert(0, str(KIT))
NAO_E_CODIGO = (".md", ".txt", ".log", ".lock")


def git(base, *args):
    r = subprocess.run(["git", "-C", str(base), *args], capture_output=True, text=True, timeout=10)
    return r.stdout if r.returncode == 0 else ""


def mudancas_de_codigo(base):
    """Arquivos de código alterados e ainda não commitados, mais os do último commit."""
    nomes = set()
    for l in git(base, "status", "--porcelain", "--untracked-files=all").splitlines():
        nome = l[3:].split(" -> ")[-1].strip().strip('"')
        nomes.add(nome)
    ct = git(base, "log", "-1", "--format=%ct").strip()
    if ct.isdigit() and time.time() - int(ct) < 6 * 3600:  # último commit recente: entra na conta
        nomes |= set(git(base, "show", "--name-only", "--format=", "HEAD").split())
    return [n for n in nomes if n and not n.startswith("docs/") and not n.endswith(NAO_E_CODIGO)
            and (base / n).is_file()]


def main():
    try:
        dados = json.load(sys.stdin)
    except Exception:
        return
    if dados.get("stop_hook_active"):
        return
    try:
        cwd = Path(dados.get("cwd") or ".")
        topo = git(cwd, "rev-parse", "--show-toplevel").strip()
        base = Path(topo) if topo else cwd
        if not (base / "docs/situacao.md").is_file():
            return
        from kit import em_producao, problemas_do_projeto
        if em_producao(base):
            return  # produção não se edita: o hook não pede para mexer em docs lá
        avisos = []
        codigo = mudancas_de_codigo(base)
        sit = [base / "docs/situacao.md"] + sorted((base / "docs/frentes").glob("*.md"))
        ultima_sit = max(p.stat().st_mtime for p in sit if p.is_file())
        novos = [n for n in codigo if (base / n).stat().st_mtime > ultima_sit + 1]
        if novos:
            mostra = ", ".join(sorted(novos)[:4]) + (" ..." if len(novos) > 4 else "")
            avisos.append(f"o código mudou ({mostra}) depois da última atualização da situação: atualize Feito/Falta "
                          "da frente em docs/frentes/ e o 'atualizado:' (se não mudou nada de estado, só toque o "
                          "'atualizado:')")
        # Só cobra o padrão dos arquivos de situação mexidos agora (não commitados). A dívida antiga
        # (frente longa, campo faltando em arquivo que ninguém tocou) fica para o `kit conferir`:
        # cobrar tudo a cada resposta custava uma rodada extra em projeto com pendência velha.
        mexidos = {l[3:].split(" -> ")[-1].strip().strip('"')
                   for l in git(base, "status", "--porcelain", "--untracked-files=all", "--", "docs").splitlines()}
        if any(m.startswith("docs/frentes/") for m in mexidos):
            mexidos.add("docs/situacao.md")  # frente criada, renomeada ou apagada: o índice tem de bater
        if mexidos:
            avisos += [f"{a}: {p}" for a, p in problemas_do_projeto(base) if a in mexidos][:6]
    except Exception:
        return
    if avisos:
        print(json.dumps({"decision": "block",
                          "reason": "Antes de encerrar, deixe a situação do projeto em dia (kit):\n- "
                                    + "\n- ".join(avisos)}, ensure_ascii=False))


main()
sys.exit(0)
