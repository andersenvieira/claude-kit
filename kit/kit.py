#!/usr/bin/env python3
"""kit: o cérebro do Claude Code em um comando só. Quem roda é o Claude; o dono não precisa digitar.
Lista de comandos com exemplos: COMANDOS.md na raiz do kit.

  kit onde <nome>        onde fica o projeto, situação e o que falta (uma linha)
  kit projetos           todos os projetos desta máquina (mapa dev, produção e site)
  kit pendencias         o que falta em cada frente em andamento, uma linha por frente
  kit conferir [pasta]   confere os arquivos de situação (campos, tamanho, nomes, documentos)
  kit iniciar [pasta]    cria docs/situacao.md no projeto (não sobrescreve)
  kit frente <nome>      cria docs/frentes/<nome>.md e põe no índice
  kit concluir <nome>    arquiva a frente e grava uma linha em docs/historico.md
  kit migrar [--aplicar] converte os ESTADO_*.md antigos em frentes (sem --aplicar só mostra)
"""
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kit_projetos import chave, citados, config, curto, linha, projetos  # noqa: E402
from kit_situacao import (FORMATO_DOC, FORMATO_FRENTE, GENERICAS, documentos_do_indice, frentes_do_indice, ler,  # noqa: E402
                          linhas_da_secao, linhas_fora_do_formato, lista, norm, validar)

for _f in (sys.stdout, sys.stderr):
    try:
        _f.reconfigure(encoding="utf-8")
    except Exception:
        pass

HOJE = date.today().isoformat()
MODELO_PROJETO = """---
projeto: {nome}
apelidos: {apelidos}
status: em andamento
atualizado: {hoje}
resumo: {resumo}
---
## Frentes
## Documentos
## Decisões gerais
"""
MODELO_FRENTE = """---
frente: {nome}
apelidos: {apelidos}
status: em andamento
atualizado: {hoje}
resumo: {resumo}
---
## Objetivo
{objetivo}
## Feito
## Falta
## Decisões
## Em aberto
"""


def em_producao(base):
    """True se a pasta fica dentro da pasta de produção do config (o kit nunca grava lá)."""
    prod = (config().get("prod") or "").strip()
    if not prod:
        return False
    try:
        Path(base).resolve().relative_to(Path(prod).expanduser().resolve())
        return True
    except ValueError:
        return False


def recusa_producao(base):
    """Para o comando que grava se a pasta for de produção. Devolve True quando recusou."""
    if em_producao(base):
        print(f"{curto(base)} fica na produção: o kit não grava lá. Rode na cópia de desenvolvimento (~/dev).")
        return True
    return False


def raiz_projeto(pasta=None):
    """Pasta do projeto: raiz do git a partir de `pasta` (ou da pasta atual)."""
    p = Path(pasta or ".").resolve()
    try:
        r = subprocess.run(["git", "-C", str(p), "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                           timeout=5)
        if r.returncode == 0 and r.stdout.strip():
            return Path(r.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        pass
    return p


def problemas_do_projeto(base):
    """Tudo que está fora do padrão num projeto: [(arquivo relativo, problema)]."""
    out = []
    sit = base / "docs/situacao.md"
    if not sit.is_file():
        return [("docs/situacao.md", "não existe (crie com `kit iniciar`)")]
    info = ler(sit)
    out += [("docs/situacao.md", p) for p in validar(info, "projeto", base.name)]
    for secao_nome, linha_ruim, formato in linhas_fora_do_formato(info):
        out.append(("docs/situacao.md", f"linha fora do formato em ## {secao_nome}: '{linha_ruim[:60]}'. "
                                        f"Formato esperado: {formato}"))
    listadas = {n for n, _, _ in frentes_do_indice(info)}
    pasta_fr = base / "docs/frentes"
    reais = {p.stem for p in pasta_fr.glob("*.md")} if pasta_fr.is_dir() else set()
    for n in sorted(listadas - reais):
        out.append(("docs/situacao.md", f"frente '{n}' listada mas docs/frentes/{n}.md não existe (mudou de nome?)"))
    for n in sorted(reais - listadas):
        out.append((f"docs/frentes/{n}.md", f"não está em ## Frentes do índice (acrescente {FORMATO_FRENTE.split('   ')[0]})"))
    for n in sorted(reais):
        finfo = ler(pasta_fr / f"{n}.md")
        out += [(f"docs/frentes/{n}.md", p) for p in validar(finfo, "frente", n)]
        st = norm(finfo["campos"].get("status", ""))
        if st == "concluido":
            out.append((f"docs/frentes/{n}.md", "concluída: rode `kit concluir " + n + "`"))
        indice = {nn: s for nn, s, _ in frentes_do_indice(info)}
        if n in indice and st and indice[n] != st:
            out.append(("docs/situacao.md", f"status de '{n}' no índice ({indice[n]}) difere do arquivo ({st})"))
    docs_listados = {d for d, _ in documentos_do_indice(info)}
    for d in sorted(docs_listados):
        if not (base / d).exists():
            out.append(("docs/situacao.md", f"documento '{d}' listado não existe (mudou de nome ou saiu?)"))
    pasta_docs = base / "docs"
    fixos = {"docs/situacao.md", "docs/historico.md"}
    for p in sorted(pasta_docs.rglob("*.md")):
        rel = str(p.relative_to(base)).replace("\\", "/")
        if rel in fixos or rel.startswith("docs/frentes/") or "/arquivo/" in rel or rel.startswith("docs/cerebro/"):
            continue
        if re.match(r"docs/ESTADO", rel):
            out.append((rel, "formato antigo: rode `kit migrar`"))
        elif rel not in docs_listados:
            out.append((rel, f"documento novo fora de ## Documentos do índice (acrescente {FORMATO_DOC.split('   ')[0]})"))
    return out


def cmd_onde(args):
    if not args:
        print("uso: kit onde <nome ou apelido>")
        return 2
    lp = projetos()
    achados, ambiguos = citados(" ".join(args), lp)
    for a, nomes in ambiguos.items():
        print(f"[kit] '{a}' serve para {' e '.join(nomes)}: diga qual.")
    for p, fr in achados:
        print(linha(p, fr))
    if not achados and not ambiguos:
        k = chave(" ".join(args))
        perto = [p["nome"] for p in lp if k and (k in chave(p["nome"]) or chave(p["nome"]) in k)]
        print("Nenhum projeto com esse nome ou apelido." + (f" Parecidos: {', '.join(perto)}" if perto else ""))
        return 1
    return 0


def cmd_projetos(_):
    lp = projetos()
    if not lp:
        cfg = config()
        print(f"Nenhum projeto encontrado (dev: {cfg['dev']}, prod: {cfg['prod'] or 'nenhuma'}).")
        return 1
    for p in lp:
        print(linha(p))
    # o mesmo apelido em dois projetos é ambíguo: avise
    donos = {}
    for p in lp:
        for a in p["apelidos"]:
            if norm(a) not in GENERICAS:
                donos.setdefault(norm(a), set()).add(p["nome"])
    for a, ns in sorted(donos.items()):
        if len(ns) > 1:
            print(f"[aviso] apelido '{a}' em {', '.join(sorted(ns))}: troque em um deles")
    return 0


def frentes_fora_dos_projetos():
    """Pastas docs/ fora dos projetos mapeados que têm frente em andamento: só ~ (docs/ da pessoa) e a pasta atual.
    Olha 2 lugares fixos; nunca varre a pasta pessoal."""
    mapeados = set()
    for p in projetos():
        for d in (p["dev"], p["prod"]):
            if d:
                mapeados.add(Path(d).resolve())
    achadas = []
    for base in (Path.home(), raiz_projeto()):
        base = base.resolve()
        if base in mapeados or not (base / "docs").is_dir() or any(a == base / "docs" for a in achadas):
            continue
        andamento = False
        pasta_fr = base / "docs/frentes"
        for arq in (sorted(pasta_fr.glob("*.md")) if pasta_fr.is_dir() else []):
            info = ler(arq)
            if info and norm(info["campos"].get("status", "")) == "em andamento":
                andamento = True
        sit = base / "docs/situacao.md"
        if not andamento and sit.is_file():
            info = ler(sit)
            andamento = bool(info) and any(st == "em andamento" for _, st, _ in frentes_do_indice(info))
        if andamento:
            achadas.append(base / "docs")
    return achadas


def cmd_pendencias(_):
    n = 0
    for p in projetos():
        for f in p["frentes"]:
            if f["status"] != "em andamento" or not f["info"]:
                continue
            itens = [l for l in linhas_da_secao(f["info"], "Falta") if l.lstrip().startswith(("-", "*", "1", "2",
                                                                                                "3", "4", "5"))]
            primeiro = itens[0].lstrip("-*0123456789. ").strip() if itens else "nada anotado"
            print(f"{p['nome']} / {f['nome']}: {len(itens)} item(ns). Próximo: {primeiro[:120]}")
            n += 1
    if not n:
        print("Nenhuma frente em andamento.")
    fora = frentes_fora_dos_projetos()
    if fora:
        print(f"há frentes fora de {curto(config().get('dev') or '~/dev')}: {', '.join(curto(p) for p in fora)}")
    return 0


def cmd_conferir(args):
    alvos = [raiz_projeto(args[0])] if args else None
    if alvos is None:
        alvos = [p["dev"] for p in projetos() if p["situacao"] and p["dev"]]
        base_atual = raiz_projeto()
        if (base_atual / "docs/situacao.md").is_file() and base_atual not in alvos:
            alvos.insert(0, base_atual)
    total = 0
    for base in alvos:
        probs = problemas_do_projeto(base)
        if probs:
            print(f"{curto(base)}:")
            for arq, prob in probs:
                print(f"  {arq}: {prob}")
            total += len(probs)
    print("Tudo no padrão." if not total else f"{total} ponto(s) para acertar.")
    return 1 if total else 0


def cmd_iniciar(args):
    base = raiz_projeto(args[0] if args else None)
    if recusa_producao(base):
        return 1
    sit = base / "docs/situacao.md"
    if sit.exists():
        print(f"Já existe: {curto(sit)}")
        return 1
    sit.parent.mkdir(parents=True, exist_ok=True)
    ap = base.name.replace("-", " ") if "-" in base.name else ""
    sit.write_text(MODELO_PROJETO.format(nome=base.name, apelidos=ap, hoje=HOJE,
                                         resumo="(1 linha: o que é o projeto)"), encoding="utf-8")
    print(f"Criado {curto(sit)}. Preencha resumo e apelidos.")
    return 0


def _acrescenta_na_secao(arq, nome_secao, linha_nova):
    linhas = arq.read_text(encoding="utf-8").splitlines()
    for i, l in enumerate(linhas):
        if l.startswith("## ") and norm(l[3:].strip()) == norm(nome_secao):
            j = i + 1
            while j < len(linhas) and not linhas[j].startswith("## "):
                j += 1
            while j > i + 1 and not linhas[j - 1].strip():
                j -= 1
            linhas.insert(j, linha_nova)
            break
    else:
        linhas += [f"## {nome_secao}", linha_nova]
    arq.write_text("\n".join(linhas) + "\n", encoding="utf-8")


def _nome_frente(nome):
    n = re.sub(r"[^a-z0-9]+", "-", norm(nome)).strip("-")
    return n


def cmd_frente(args):
    if not args:
        print("uso: kit frente <nome> [resumo]")
        return 2
    base = raiz_projeto()
    if recusa_producao(base):
        return 1
    sit = base / "docs/situacao.md"
    if not sit.is_file():
        print("Projeto sem docs/situacao.md: rode `kit iniciar` antes.")
        return 1
    nome = _nome_frente(args[0])
    resumo = " ".join(args[1:]) or "(1 linha: o que esta frente entrega)"
    arq = base / "docs/frentes" / f"{nome}.md"
    if arq.exists():
        print(f"Já existe: {curto(arq)}")
        return 1
    arq.parent.mkdir(parents=True, exist_ok=True)
    arq.write_text(MODELO_FRENTE.format(nome=nome, apelidos="", hoje=HOJE, resumo=resumo, objetivo=""),
                   encoding="utf-8")
    _acrescenta_na_secao(sit, "Frentes", f"- {nome} (em andamento): {resumo}")
    print(f"Criada {curto(arq)} e listada no índice.")
    return 0


def cmd_concluir(args):
    if not args:
        print("uso: kit concluir <frente>")
        return 2
    base = raiz_projeto()
    if recusa_producao(base):
        return 1
    nome = _nome_frente(args[0])
    arq = base / "docs/frentes" / f"{nome}.md"
    sit = base / "docs/situacao.md"
    if not arq.is_file() or not sit.is_file():
        print(f"Não achei {curto(arq)} ou o índice.")
        return 1
    info = ler(arq)
    resumo = info["campos"].get("resumo", "")
    destino = base / "docs/frentes/arquivo" / f"{nome}.md"
    destino.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(arq), str(destino))
    linhas = [l for l in sit.read_text(encoding="utf-8").splitlines()
              if not re.match(rf"^-\s+{re.escape(nome)}\s+\(", l.strip())]
    sit.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    hist = base / "docs/historico.md"
    if not hist.exists():
        hist.write_text("# Histórico\nUma linha por frente concluída. Detalhe em docs/frentes/arquivo/.\n",
                        encoding="utf-8")
    with hist.open("a", encoding="utf-8") as h:
        h.write(f"- {HOJE} {nome}: {resumo} (docs/frentes/arquivo/{nome}.md)\n")
    print(f"Frente {nome} arquivada e registrada em docs/historico.md.")
    return 0


def _estados_antigos(base):
    pastas = [base / "docs", base / "docs/cerebro"]
    return sorted({p for d in pastas if d.is_dir() for p in d.glob("ESTADO*.md")})


def cmd_migrar(args):
    """Cria frentes a partir dos ESTADO_*.md antigos. Não apaga nem sobrescreve nada."""
    aplicar = "--aplicar" in args
    resto = [a for a in args if a != "--aplicar"]
    if resto:
        bases = [raiz_projeto(resto[0])]
        if recusa_producao(bases[0]):
            return 1
    else:
        todos = projetos()
        bases = [p["dev"] for p in todos if p["dev"]]
        so_prod = [p["nome"] for p in todos if not p["dev"] and p["prod"] and _estados_antigos(p["prod"])]
        if so_prod:
            print(f"Sem cópia em dev, pulei (o kit não grava na produção): {', '.join(so_prod)}")
    n = 0
    for base in bases:
        for est in _estados_antigos(base):
            info = ler(est)
            c = info["campos"]
            nome = _nome_frente(re.sub(r"^ESTADO_?", "", est.stem, flags=re.I) or "geral")
            destino = base / "docs/frentes" / f"{nome}.md"
            acao = "já existe, pulei" if destino.exists() else ("criada" if aplicar else "seria criada")
            print(f"{curto(est)} -> docs/frentes/{nome}.md ({acao}; {info['linhas']} linhas)")
            n += 1
            if not aplicar or destino.exists():
                continue
            corpo = "\n".join(info["texto"][info["corpo_ini"]:])
            st = norm(c.get("status", ""))
            st = st if st in ("em andamento", "pausado", "concluido") else "em andamento"
            resumo = (c.get("resumo") or c.get("ultimo") or c.get("assunto") or c.get("titulo") or "").replace("\n", " ")
            apelidos = ", ".join(a for a in lista(c.get("palavras")) if norm(a) not in GENERICAS)
            destino.parent.mkdir(parents=True, exist_ok=True)
            texto = MODELO_FRENTE.format(nome=nome, apelidos=apelidos, hoje=c.get("atualizado") or HOJE,
                                         resumo=resumo[:160], objetivo=c.get("assunto") or c.get("titulo") or "")
            texto = texto.replace("status: em andamento", f"status: {st}", 1)
            texto += f"\n<!-- migrado de {est.name} em {HOJE}: reorganize nas seções acima e apague daqui para baixo -->\n"
            texto += corpo + "\n"
            destino.write_text(texto, encoding="utf-8")
            sit = base / "docs/situacao.md"
            if not sit.exists():
                cmd_iniciar([str(base)])
            _acrescenta_na_secao(sit, "Frentes", f"- {nome} ({st}): {resumo[:100]}")
    if not n:
        print("Nenhum ESTADO_*.md antigo encontrado.")
    elif not aplicar:
        print("Nada foi gravado. Para criar: kit migrar --aplicar (os ESTADO antigos ficam onde estão).")
    return 0


COMANDOS = {"onde": cmd_onde, "projetos": cmd_projetos, "pendencias": cmd_pendencias, "conferir": cmd_conferir,
            "iniciar": cmd_iniciar, "frente": cmd_frente, "concluir": cmd_concluir, "migrar": cmd_migrar}


def main(argv):
    if not argv or argv[0] not in COMANDOS:
        print(__doc__.strip())
        return 0 if not argv else 2
    return COMANDOS[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
