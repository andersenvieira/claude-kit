#!/usr/bin/env python3
"""Teste do cérebro v3: leitor único da situação, comando kit, hook projeto-citado e hook situacao-em-dia.
Monta uma máquina de mentira (HOME temporária, ~/dev, pasta de produção e nginx de teste).
Uso: python3 testes/teste-kit-situacao.py"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KIT / "kit"))
from kit_situacao import ler, validar  # noqa: E402

ok = total = 0


def caso(nome, cond, extra=""):
    global ok, total
    total += 1
    ok += bool(cond)
    print(("PASS" if cond else "FAIL") + " - " + nome + ("" if cond else f"  {extra}"))


def escreve(p, texto):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(texto, encoding="utf-8")


SIT = """---
projeto: filacard
apelidos: fila card, cartoes da fila
status: em andamento
atualizado: 2026-12-10
resumo: Fila de atendimento com cartões
---
## Frentes
- login (em andamento): refazer a tela de login
- relatorios (pausado): relatório mensal
## Documentos
- docs/requisitos.md: regras do produto
## Decisões gerais
- Laravel 11
"""
FRENTE = """---
frente: {nome}
apelidos: {apelidos}
status: {status}
atualizado: 2026-12-10
resumo: {resumo}
---
## Objetivo
Algo.
## Feito
- base pronta
## Falta
- validar senha
- limitar tentativas
## Decisões
## Em aberto
"""

with tempfile.TemporaryDirectory() as h:
    home = Path(h)
    dev = home / "dev"
    proj = dev / "filacard"
    escreve(proj / "docs/situacao.md", SIT)
    escreve(proj / "docs/frentes/login.md", FRENTE.format(nome="login", apelidos="tela de entrada",
                                                         status="em andamento", resumo="refazer a tela de login"))
    escreve(proj / "docs/frentes/relatorios.md", FRENTE.format(nome="relatorios", apelidos="", status="pausado",
                                                              resumo="relatório mensal"))
    escreve(proj / "docs/requisitos.md", "# Requisitos\n")
    escreve(proj / "app/Login.php", "<?php\n")
    escreve(dev / "outro/README.md", "x\n")
    www = home / "www"
    (www / "filacard").mkdir(parents=True)
    nginx = home / "nginx"
    escreve(nginx / "filacard.conf", f"server {{ server_name filacard.exemplo.test; root {www}/filacard/public; }}\n")
    cfg = home / "kit.json"
    cfg.write_text(json.dumps({"dev": str(dev), "prod": str(www), "nginx": [str(nginx)]}), encoding="utf-8")
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), KIT_CONFIG=str(cfg), PYTHONIOENCODING="cp1252",
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    for c in (["init", "-q"], ["add", "."], ["commit", "-qm", "inicio"]):
        subprocess.run(["git", "-C", str(proj), *c], env=env, capture_output=True)

    def roda(script, entrada=None, args=(), cwd=proj):
        r = subprocess.run([sys.executable, str(script), *args], env=env, cwd=str(cwd), timeout=30,
                           input=json.dumps(entrada or {}, ensure_ascii=False).encode("utf-8"), capture_output=True)
        return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")

    def kit(*args, cwd=proj):
        return roda(KIT / "kit/kit.py", None, args, cwd)

    # 1. leitor único
    info = ler(proj / "docs/situacao.md")
    caso("situação válida não tem problema", validar(info, "projeto", "filacard") == [],
         validar(info, "projeto", "filacard"))
    finfo = ler(proj / "docs/frentes/login.md")
    caso("frente válida não tem problema", validar(finfo, "frente", "login") == [], validar(finfo, "frente", "login"))
    caso("faixa do Falta em linhas", info and finfo["secoes"]["Falta"] == (13, 14), finfo["secoes"])
    ruim = home / "ruim.md"
    escreve(ruim, "---\ntitulo: x\nultimo: y\nprojeto: outro\nstatus: feito\natualizado: ontem\nresumo: z\n---\n")
    probs = " | ".join(validar(ler(ruim), "projeto", "filacard"))
    caso("rejeita campo antigo titulo:/ultimo:", "campo desconhecido titulo" in probs and "ultimo" in probs, probs)
    caso("identidade é a pasta, não o texto", "diferente do nome da pasta" in probs, probs)
    caso("rejeita status e data inválidos", "status 'feito'" in probs and "não é data" in probs, probs)

    # 2. hook projeto-citado
    H = KIT / "hooks"
    cod, out, err = roda(H / "projeto-citado.py", {"prompt": "como está o filacard?"}, cwd=home)
    ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""
    caso("cita projeto: uma linha com dev, prod e site", "dev ~/dev/filacard" in ctx and "prod ~/www/filacard" in ctx
         and "filacard.exemplo.test" in ctx, out + err)
    caso("cita projeto: frentes e faixa do Falta", "login (em andamento, Falta em docs/frentes/login.md l.13-14)" in ctx,
         ctx)
    caso("linha curta (menos de 600 caracteres)", 0 < len(ctx) < 600, len(ctx))
    cod, out, err = roda(H / "projeto-citado.py", {"prompt": "mexer na tela de entrada do fila card"}, cwd=home)
    ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""
    caso("apelido com espaço e frente pelo apelido", "login (" in ctx and "relatorios" not in ctx, out + err)
    cod, out, err = roda(H / "projeto-citado.py", {"prompt": "bom dia, tudo certo?"}, cwd=home)
    caso("sem projeto citado: não acrescenta nada", cod == 0 and out == "", out + err)
    cod, out, err = roda(H / "projeto-citado.py", {"prompt": "olha o login"}, cwd=home)
    caso("palavra comum não dispara", out == "", out)
    escreve(dev / "outro/docs/situacao.md", SIT.replace("projeto: filacard", "projeto: outro")
            .replace("apelidos: fila card, cartoes da fila", "apelidos: cartoes da fila"))
    cod, out, err = roda(H / "projeto-citado.py", {"prompt": "e os cartoes da fila?"}, cwd=home)
    caso("apelido em dois projetos: pede para escolher", "serve para" in out and "pergunte qual" in out, out + err)

    # 3. comando kit
    cod, out, err = kit("onde", "filacard")
    caso("kit onde", cod == 0 and "situação" in out, out + err)
    cod, out, err = kit("projetos")
    caso("kit projetos avisa apelido repetido", "[aviso] apelido 'cartoes da fila'" in out, out)
    cod, out, err = kit("pendencias")
    caso("kit pendencias", "filacard / login: 2 item(ns). Próximo: validar senha" in out, out + err)
    cod, out, err = kit("conferir", str(proj))
    caso("kit conferir: projeto no padrão", cod == 0 and "Tudo no padrão" in out, out + err)
    (proj / "docs/frentes/relatorios.md").rename(proj / "docs/frentes/relatorio-mensal.md")
    escreve(proj / "docs/novo-plano.md", "# plano\n")
    cod, out, err = kit("conferir", str(proj))
    caso("conferir pega frente renomeada", "relatorios' listada mas" in out and "relatorio-mensal.md: não está" in out,
         out)
    caso("conferir pega documento novo", "docs/novo-plano.md: documento novo" in out, out)
    (proj / "docs/frentes/relatorio-mensal.md").rename(proj / "docs/frentes/relatorios.md")
    (proj / "docs/novo-plano.md").unlink()
    cod, out, err = kit("frente", "Exportar CSV", "exportar a fila")
    caso("kit frente cria e lista no índice", (proj / "docs/frentes/exportar-csv.md").is_file()
         and "- exportar-csv (em andamento): exportar a fila" in (proj / "docs/situacao.md").read_text(), out + err)
    cod, out, err = kit("concluir", "exportar-csv")
    caso("kit concluir arquiva e grava histórico", (proj / "docs/frentes/arquivo/exportar-csv.md").is_file()
         and "exportar-csv" in (proj / "docs/historico.md").read_text()
         and "exportar-csv" not in (proj / "docs/situacao.md").read_text(), out + err)

    # 4. migrar
    antigo = dev / "velho"
    escreve(antigo / "docs/ESTADO_PAGAMENTO.md", "---\nassunto: Pagamento PIX\nprojeto: velho\npalavras: pix, cobranca\n"
            "status: em andamento\natualizado: 2026-11-01\nresumo: falta webhook\n---\n## Falta\n- webhook\n")
    cod, out, err = kit("migrar", str(antigo))
    caso("migrar sem --aplicar não grava", "seria criada" in out and not (antigo / "docs/frentes").exists(), out + err)
    cod, out, err = kit("migrar", str(antigo), "--aplicar")
    f = antigo / "docs/frentes/pagamento.md"
    caso("migrar --aplicar cria frente e índice, mantém o antigo", f.is_file() and (antigo / "docs/ESTADO_PAGAMENTO.md")
         .is_file() and "pagamento (em andamento)" in (antigo / "docs/situacao.md").read_text(), out + err)
    caso("migrar leva palavras para apelidos", "apelidos: pix, cobranca" in f.read_text(), f.read_text()[:200])

    # 5. hook situacao-em-dia (Stop)
    S = H / "situacao-em-dia.py"
    subprocess.run(["git", "-C", str(proj), "add", "."], env=env, capture_output=True)
    subprocess.run(["git", "-C", str(proj), "commit", "-qm", "situação"], env=env, capture_output=True)
    for p in [proj / "docs/situacao.md", *(proj / "docs/frentes").glob("*.md")]:
        os.utime(p, (time.time() - 60, time.time() - 60))
    escreve(proj / "app/Login.php", "<?php // mudou\n")
    cod, out, err = roda(S, {"cwd": str(proj), "stop_hook_active": False})
    caso("Stop: código mudou e situação não -> pede atualizar", '"block"' in out and "app/Login.php" in out, out + err)
    cod, out, err = roda(S, {"cwd": str(proj), "stop_hook_active": True})
    caso("Stop: não entra em laço", out == "", out)
    os.utime(proj / "docs/frentes/login.md", None)
    cod, out, err = roda(S, {"cwd": str(proj), "stop_hook_active": False})
    caso("Stop: situação em dia -> silêncio", out == "", out + err)
    cod, out, err = roda(S, {"cwd": str(home), "stop_hook_active": False}, cwd=home)
    caso("Stop: fora de projeto -> silêncio", cod == 0 and out == "", out + err)
    # dívida antiga em arquivo não mexido: o Stop não cobra (fica para o kit conferir)
    longa = FRENTE.format(nome="relatorios", apelidos="", status="pausado", resumo="relatório mensal") + "- x\n" * 90
    escreve(proj / "docs/frentes/relatorios.md", longa)
    subprocess.run(["git", "-C", str(proj), "add", "."], env=env, capture_output=True)
    subprocess.run(["git", "-C", str(proj), "commit", "-qm", "divida"], env=env, capture_output=True)
    escreve(proj / "app/Login.php", "<?php // mudou de novo\n")
    os.utime(proj / "docs/frentes/login.md", None)
    cod, out, err = roda(S, {"cwd": str(proj), "stop_hook_active": False})
    caso("Stop: frente longa antiga não mexida -> não cobra", out == "", out + err)
    escreve(proj / "docs/frentes/relatorios.md", longa + "- y\n")
    cod, out, err = roda(S, {"cwd": str(proj), "stop_hook_active": False})
    caso("Stop: frente longa mexida agora -> cobra", '"block"' in out and "relatorios.md" in out, out + err)
    subprocess.run(["git", "-C", str(proj), "checkout", "-q", "--", "docs/frentes/relatorios.md"], env=env)

    # 6. produção: o kit não grava lá e o Stop não pede para mexer
    pprod = www / "filacard"
    escreve(pprod / "docs/ESTADO_X.md", "---\nassunto: x\nstatus: em andamento\natualizado: 2026-11-01\n---\n## Falta\n- a\n")
    cod, out, err = kit("migrar", str(pprod), "--aplicar")
    caso("migrar recusa pasta de produção", cod == 1 and not (pprod / "docs/frentes").exists(), out + err)
    cod, out, err = kit("iniciar", str(pprod))
    caso("iniciar recusa pasta de produção", cod == 1 and not (pprod / "docs/situacao.md").exists(), out + err)
    so = www / "soprod"
    escreve(so / "docs/ESTADO_Y.md", "---\nassunto: y\n---\n## Falta\n- b\n")
    cod, out, err = kit("migrar", "--aplicar")
    caso("migrar geral pula projeto só de produção", "soprod" in out and not (so / "docs/frentes").exists(), out + err)
    escreve(pprod / "docs/situacao.md", SIT)
    subprocess.run(["git", "-C", str(pprod), "init", "-q"], env=env)
    escreve(pprod / "app/x.php", "<?php\n")
    cod, out, err = roda(S, {"cwd": str(pprod), "stop_hook_active": False}, cwd=pprod)
    caso("Stop: pasta de produção -> silêncio", out == "", out + err)

print(f"{ok}/{total}")
sys.exit(0 if ok == total else 1)
