#!/usr/bin/env python3
"""kit: o cérebro do Claude Code em um comando só. Quem roda é o Claude; o dono não precisa digitar.
Lista de comandos com exemplos: COMANDOS.md na raiz do kit.

  kit onde <nome>        onde fica o projeto, situação e o que falta (uma linha)
  kit projetos           todos os projetos desta máquina (mapa dev, produção e site)
  kit pendencias         o que falta em cada frente em andamento, uma linha por frente
  kit conferir [pasta]   confere os arquivos de situação (campos, tamanho, nomes, documentos)
  kit iniciar [pasta]    cria docs/situacao.md no projeto (não sobrescreve)
  kit apelido <projeto> "<palavra>"
                         acrescenta um apelido em docs/situacao.md (recusa palavra curta ou comum demais)
  kit frente <nome>      cria docs/frentes/<nome>.md e põe no índice
  kit concluir <nome>    arquiva a frente e grava uma linha em docs/historico.md
  kit migrar [--aplicar] converte os ESTADO_*.md antigos em frentes (sem --aplicar só mostra)
  kit shot <url> [largura] [saida.png]
                         captura a tela com o chromium (padrão 390 px) e reprova rolagem lateral, texto cortado
                         com "…" e alvo de toque menor que 44 px (saída 0 ok, 1 reprovou, 2 uso, 3 sem chromium)
  kit env <arquivo .env> lista as chaves sem mostrar senha: só configuração comum (APP_ENV, DB_HOST...) aparece
  kit area criar <projeto> <assunto>
                         cria uma pasta de teste nova ~/testes/<projeto>/<data>-<assunto> (+2, +3...) e imprime o caminho
  kit area listar        o que está aberto, com tamanho e idade (marca o que passou de 7 dias)
  kit area fechar <projeto> <nome da pasta>
                         apaga essa pasta (aceita o assunto quando só há uma dele; nunca fora de ~/testes; não segue atalho)
"""
import base64
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path
from urllib.parse import unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kit_area  # noqa: E402
from kit_projetos import anotacao_vencida, aviso_vencida, chave, citados, config, curto, linha, projetos  # noqa: E402
from kit_situacao import (FORMATO_DOC, FORMATO_FRENTE, GENERICAS, RX_FM, apelido_invalido,  # noqa: E402
                          documentos_do_indice, frentes_do_indice, ler, linhas_da_secao, linhas_fora_do_formato, lista,
                          norm, validar)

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


def _frente_do_estado(est):
    return _nome_frente(re.sub(r"^ESTADO_?", "", est.stem, flags=re.I) or "geral")


def _conserto_do_estado(base, rel):
    """ESTADO antigo: migrar só esta pasta; se a frente já existe (migrar pula), resta arquivar."""
    p = Path(rel)
    if p.parent.as_posix() != "docs":
        return "formato antigo: mova para docs/arquivo/"
    frente = f"docs/frentes/{_frente_do_estado(p)}.md"
    if (base / frente).is_file():
        return f"ESTADO antigo e a frente {frente} já existe: mova para docs/arquivo/"
    pasta = curto(base)
    if os.name == "nt" or " " in pasta:
        pasta = f'"{base}"'
    return f"formato antigo: rode `kit migrar {pasta} --aplicar` e depois mova para docs/arquivo/"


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
            out.append((rel, _conserto_do_estado(base, rel)))
        elif rel not in docs_listados:
            out.append((rel, f"documento novo fora de ## Documentos do índice (acrescente {FORMATO_DOC.split('   ')[0]})"))
    return out


def cmd_onde(args):
    if not args:
        print("uso: kit onde <nome ou apelido>")
        return 2
    lp = projetos()
    achados, ambiguos = citados(" ".join(args), lp)
    if not achados and not ambiguos:  # nome da pasta escrito por inteiro acha mesmo sendo palavra comum
        achados = [(p, []) for p in lp if norm(p["nome"]) == norm(" ".join(args))]
    for a, nomes in ambiguos.items():
        print(f"[kit] '{a}' serve para {' e '.join(nomes)}: diga qual.")
    for p, fr in achados:
        print(linha(p, fr))
        aviso = aviso_vencida(p)
        if aviso:
            print(aviso)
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
    n, vencidas = 0, []
    for p in projetos():
        vencidas.append(aviso_vencida(p))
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
    for aviso in filter(None, vencidas):
        print(aviso)
    fora = frentes_fora_dos_projetos()
    if fora:
        print(f"há frentes fora de {curto(config().get('dev') or '~/dev')}: {', '.join(curto(p) for p in fora)}")
    return 0


def _projetos_a_conferir(pasta, lp):
    """O projeto mapeado dono da pasta (dev ou produção); fora do mapa, um montado dos arquivos dela."""
    for p in lp:
        if pasta.resolve() in [Path(d).resolve() for d in (p["dev"], p["prod"]) if d]:
            return [p]
    sit = pasta / "docs/situacao.md"
    if not sit.is_file():
        return []
    frentes = [{"info": ler(f)} for f in sorted((pasta / "docs/frentes").glob("*.md"))]
    return [{"nome": pasta.name, "dev": pasta, "prod": None, "info": ler(sit), "frentes": frentes}]


def anotacoes_vencidas(pasta=None):
    """[(pasta da anotação, data dela, data do commit, onde)] de um projeto (`pasta`) ou de todos, mais a atual."""
    lp = projetos()
    if pasta:
        lidos = _projetos_a_conferir(pasta, lp)
    else:
        atual = _projetos_a_conferir(raiz_projeto(), lp)
        lidos = lp + [p for p in atual if p not in lp]
    achadas = []
    for p in lidos:
        v = anotacao_vencida(p)
        if v:
            achadas.append((p["dev"] or p["prod"], *v))
    return achadas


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
    vencidas = anotacoes_vencidas(raiz_projeto(args[0]) if args else None)
    if vencidas:
        print("Anotações vencidas (há commit depois do `atualizado:`):")
        for base, anotada, data, onde in vencidas:
            print(f"  {curto(base)}: anotação de {anotada}, commit de {data} {onde}")
        total += len(vencidas)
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


def _projeto_pelo_nome(nome, lp):
    """(projeto, mensagem de erro): primeiro pelo nome exato da pasta, depois por apelido (só se for um)."""
    for p in lp:
        if chave(p["nome"]) == chave(nome):
            return p, None
    achados, ambiguos = citados(nome, lp)
    if len(achados) == 1 and not ambiguos:
        return achados[0][0], None
    if achados or ambiguos:
        nomes = sorted({p["nome"] for p, _ in achados} | {n for ns in ambiguos.values() for n in ns})
        return None, f"'{nome}' serve para {' e '.join(nomes)}: diga o nome da pasta."
    return None, f"Nenhum projeto com o nome ou apelido '{nome}'."


def cmd_apelido(args):
    if len(args) < 2:
        print('uso: kit apelido <projeto> "<palavra>"')
        return 2
    motivo = apelido_invalido(" ".join(args[1:]))
    if motivo:
        print(f"Recusado: {motivo}.")
        return 1
    palavra = " ".join(" ".join(args[1:]).split())
    lp = projetos()
    p, erro = _projeto_pelo_nome(args[0], lp)
    if erro:
        print(erro)
        return 1
    if not p["dev"]:
        print(f"{p['nome']} só existe em produção ({curto(p['prod'])}): o kit não grava lá.")
        return 1
    if recusa_producao(p["dev"]):
        return 1
    if p["copia"]:
        print(f"{p['nome']} é cópia de trabalho do git: só atende pelo próprio nome. Grave o apelido no projeto original.")
        return 1
    sit = p["dev"] / "docs/situacao.md"
    alvo = Path(os.path.realpath(sit))  # link simbólico: grava no destino
    try:
        texto = alvo.read_bytes().decode("utf-8") if alvo.is_file() else ""
    except UnicodeDecodeError:
        print(f"{curto(sit)} não está em UTF-8: não alterei nada.")
        return 1
    except OSError as e:
        print(f"Não consegui ler {curto(sit)}: {e.strerror or e}.")
        return 1
    t = texto if texto.endswith("\n") else texto + "\n"
    m = RX_FM.match(t)
    if not m:
        print(f"{p['nome']} sem docs/situacao.md com cabeçalho: rode `kit iniciar` antes.")
        return 1
    fm = t[m.start(1):m.end(1)].split("\n")
    pos = next((i for i, ln in enumerate(fm) if ln.split(":", 1)[0].strip() == "apelidos" and ":" in ln), None)
    atuais = lista(fm[pos].split(":", 1)[1]) if pos is not None else []
    if any(chave(a) == chave(palavra) for a in atuais) or chave(p["nome"]) == chave(palavra):
        print(f"{p['nome']} já atende por '{palavra}'.")
        return 0
    # Troca só a linha `apelidos:` pelo deslocamento no texto: o resto do arquivo não é reescrito.
    inicios, o = [], m.start(1)
    for ln in fm:
        inicios.append(o)
        o += len(ln) + 1
    if pos is not None:
        base = fm[pos].rstrip()
        resto = fm[pos][len(base):]  # espaços e \r do fim da linha
        nova = base + (" " if base.endswith(":") else ", ") + palavra + resto
        t = t[:inicios[pos]] + nova + t[inicios[pos] + len(fm[pos]):]
    else:
        eol = "\r\n" if "\r\n" in t[:m.end()] else "\n"
        i = 1 if fm and fm[0].startswith("projeto:") else 0
        if i < len(fm):
            t = t[:inicios[i]] + "apelidos: " + palavra + eol + t[inicios[i]:]
        else:
            t = t[:m.end(1)] + eol + "apelidos: " + palavra + t[m.end(1):]
    if not texto.endswith("\n"):
        t = t[:-1]
    tmp = alvo.with_name(alvo.name + ".tmp")
    try:
        modo = stat.S_IMODE(alvo.stat().st_mode)
        tmp.write_bytes(t.encode("utf-8"))
        os.chmod(tmp, modo)
        os.replace(tmp, alvo)
    except OSError as e:
        tmp.unlink(missing_ok=True)
        print(f"Não consegui gravar {curto(sit)}: {e.strerror or e}.")
        return 1
    outros = [q["nome"] for q in lp if q is not p and any(chave(a) == chave(palavra) for a in q["apelidos"])]
    print(f"Apelido '{palavra}' gravado em {curto(sit)}.")
    if outros:
        n = "dois" if len(outros) == 1 else str(len(outros) + 1)
        print(f"Atenção: agora serve para {n}, vou perguntar ({', '.join(sorted(outros + [p['nome']]))}).")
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
            nome = _frente_do_estado(est)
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


# ---- kit shot: captura de tela e medida (celular primeiro) ----
LARGURA_PADRAO = 390
ALVO_MINIMO_PX = 44
LARGURA_CELULAR_MAX = 768  # a regra do alvo de toque vale de celular/tablet para baixo
TEMPO_CHROMIUM_S = 90
CHROMIUM_FIXOS = ("/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome")
ORIENTACAO_CHROMIUM = ("Sem chromium nesta máquina. Instale (Debian/Ubuntu: sudo apt install chromium) ou aponte o "
                       "executável em KIT_CHROMIUM=/caminho/do/chromium. Sem ele, confira a tela no navegador, "
                       "em 390 e em 1280 px.")

# A medida é uma função JS que o chromium executa dentro da página (protocolo de depuração pelo pipe, sem rede e sem
# biblioteca). Sem esse pipe (Windows, chromium diferente), cai na captura simples e avisa "MEDIDA: indisponível".
JS_MEDIR = r"""
function medir(d, w, celular, minimo) {
  function texto(el) { return (el.innerText || el.value || el.getAttribute('aria-label') || el.title || '').trim().replace(/\s+/g, ' ').slice(0, 40); }
  var raiz = d.documentElement;
  var m = {largura: w.innerWidth, conteudo: Math.max(raiz.scrollWidth, d.body ? d.body.scrollWidth : 0),
           altura: Math.max(raiz.scrollHeight, d.body ? d.body.scrollHeight : 0), cortados: [], pequenos: []};
  var todos = d.body ? d.body.querySelectorAll('*') : [];
  for (var i = 0; i < todos.length && i < 4000; i++) {
    var el = todos[i], c = w.getComputedStyle(el), r = el.getBoundingClientRect();
    if (!(r.width > 0 && r.height > 0) || c.display === 'none' || c.visibility === 'hidden') continue;
    var corta = (c.overflowX !== 'visible' && el.scrollWidth > el.clientWidth + 1 && c.textOverflow === 'ellipsis')
             || (c.overflow === 'hidden' && c.webkitLineClamp && c.webkitLineClamp !== 'none' && el.scrollHeight > el.clientHeight + 1);
    if (corta && m.cortados.length < 8) m.cortados.push({tag: el.tagName.toLowerCase(), texto: texto(el)});
    if (celular && el.matches('a[href],button,input:not([type=hidden]),select,textarea,summary,[role=button],[role=tab],[role=menuitem]')) {
      var emTexto = el.tagName === 'A' && c.display === 'inline' && el.parentElement &&
                    (el.parentElement.textContent || '').length > (el.textContent || '').length + 12;
      var tipo = (el.getAttribute('type') || '').toLowerCase();
      var comRotulo = (tipo === 'checkbox' || tipo === 'radio') && el.labels && el.labels.length;
      if ((r.width < minimo - 0.5 || r.height < minimo - 0.5) && !emTexto && !comRotulo && m.pequenos.length < 8)
        m.pequenos.push({tag: el.tagName.toLowerCase(), texto: texto(el), w: Math.round(r.width), h: Math.round(r.height)});
    }
  }
  return m;
}
"""


def achar_chromium():
    """Executável do chromium: KIT_CHROMIUM (se definido, vale só ele), depois PATH, depois os caminhos comuns."""
    pedido = os.environ.get("KIT_CHROMIUM")
    if pedido is not None:
        return pedido if pedido and os.access(pedido, os.X_OK) and Path(pedido).is_file() else None
    for nome in ("chromium", "chromium-browser", "google-chrome"):
        achado = shutil.which(nome)
        if achado:
            return achado
    return next((c for c in CHROMIUM_FIXOS if os.access(c, os.X_OK)), None)


HOSTS_LOCAIS = ("localhost", "127.0.0.1")
ORIENTACAO_DESTINO = ("Só abro páginas de teste: http://localhost, http://127.0.0.1, um domínio de staging "
                      "(`<nome>-staging.<domínio>` com o domínio em \"staging_dominios\" do config, ou o endereço exato em "
                      "\"staging\") ou um arquivo dentro da pasta do projeto atual (nunca .env).")


def _hosts_de_staging():
    """(dominios, hosts) do config do kit: "staging_dominios" (base de `<nome>-staging.<dominio>`) e entradas com ponto de "staging"."""
    try:
        cfg = config()
    except Exception:
        return (), ()
    doms = cfg.get("staging_dominios")
    lista = cfg.get("staging")
    doms = tuple(d.strip().lower().strip(".") for d in doms if isinstance(d, str) and d.strip()) if isinstance(doms, list) else ()
    hosts = tuple(h.strip().lower() for h in lista if isinstance(h, str) and "." in h and "/" not in h) if isinstance(lista, list) else ()
    return doms, hosts


def _host_permitido(host):
    host = (host or "").lower().rstrip(".")
    if host in HOSTS_LOCAIS:
        return True
    doms, hosts = _hosts_de_staging()
    return host in hosts or any(host.endswith("-staging." + d) for d in doms)


def _arquivo_permitido(caminho):
    """Arquivo existente dentro da pasta do projeto atual (links resolvidos) e que não é .env*."""
    try:
        real = Path(caminho).expanduser().resolve()
        base = Path.cwd().resolve()
        rel = real.relative_to(base)
    except (ValueError, OSError, RuntimeError):
        return None
    if not real.is_file() or any(parte.lower().startswith(".env") for parte in rel.parts):
        return None
    return real


def _url_da_pagina(entrada):
    """(url, motivo): só http(s) de máquina local ou de staging e arquivo do projeto atual; o resto vem com o motivo."""
    if re.match(r"(?i)https?://", entrada):
        try:
            host = urlparse(entrada).hostname
        except ValueError:
            host = None
        autoridade = re.split(r"[/?#]", entrada.split("://", 1)[1], maxsplit=1)[0]
        # barra invertida e "@" na parte do host (usuário:senha@host) enganam o leitor da URL: recusa
        if "\\" in entrada or "@" in autoridade or re.search(r"\s", entrada):
            return None, f"Endereço não aceito (barra invertida ou @ no endereço): {entrada}. " + ORIENTACAO_DESTINO
        if host and _host_permitido(host):
            return entrada, None
        return None, f"Endereço fora da lista de teste: {entrada}. " + ORIENTACAO_DESTINO
    if re.match(r"(?i)file:", entrada):
        partes = urlparse(entrada)
        caminho = unquote(partes.path) if partes.netloc in ("", "localhost") else ""
    elif re.match(r"(?i)[a-z][a-z0-9+.-]*:", entrada) and not Path(entrada).exists():
        return None, f"Endereço não aceito: {entrada}. " + ORIENTACAO_DESTINO
    else:
        caminho = entrada
    real = _arquivo_permitido(caminho) if caminho else None
    if real is None:
        return None, f"Arquivo não aceito: {entrada}. " + ORIENTACAO_DESTINO
    return real.as_uri(), None


def _sem_sandbox():
    """--no-sandbox só como root, em contêiner ou se KIT_SEM_SANDBOX=1 (kernel sem user namespace). Fora disso, com sandbox."""
    if os.environ.get("KIT_SEM_SANDBOX") == "1":
        return True
    try:
        return os.geteuid() == 0 or os.path.exists("/.dockerenv") or os.path.exists("/run/.containerenv")
    except AttributeError:  # Windows
        return False


def _args_base():
    return ["--headless", *(["--no-sandbox"] if _sem_sandbox() else []), "--disable-gpu", "--hide-scrollbars",
            "--disable-dev-shm-usage"]


def _chromium(exe, *args, perfil):
    return subprocess.run([exe, *_args_base(), f"--user-data-dir={perfil}", *args],
                          capture_output=True, text=True, timeout=TEMPO_CHROMIUM_S, encoding="utf-8", errors="replace")


class _Cdp:
    """Protocolo de depuração do chromium por pipe (--remote-debugging-pipe): JSON separado por byte nulo, fd 3 entra e fd 4 sai."""

    def __init__(self, exe, perfil):
        c_r, c_w = os.pipe()
        r_r, r_w = os.pipe()
        try:
            self.proc = subprocess.Popen(
                ["/bin/sh", "-c", f'exec "$0" "$@" 3<&{c_r} 4>&{r_w}', exe, *_args_base(),
                 "--remote-debugging-pipe", f"--user-data-dir={perfil}",
                 "about:blank"],
                pass_fds=(c_r, r_w), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True)
        finally:
            os.close(c_r)
            os.close(r_w)
        self.escrita, self.leitura = c_w, r_r
        self.buffer, self.eventos, self.proximo = b"", [], 0

    def _ler(self, limite):
        """Mensagens já recebidas e, se não houver, as da próxima leitura (espera até `limite`)."""
        import select
        while True:
            if b"\0" in self.buffer:
                bruto, self.buffer = self.buffer.split(b"\0", 1)
                if bruto.strip():
                    yield json.loads(bruto.decode("utf-8", "replace"))
                continue
            pronto, _, _ = select.select([self.leitura], [], [], max(limite - time.monotonic(), 0))
            if not pronto:
                raise TimeoutError("o chromium não respondeu a tempo")
            dado = os.read(self.leitura, 1 << 20)
            if not dado:
                raise EOFError("o chromium fechou o pipe")
            self.buffer += dado

    def chamar(self, metodo, params=None, sessao=None, segundos=30):
        self.proximo += 1
        pedido = {"id": self.proximo, "method": metodo, "params": params or {}}
        if sessao:
            pedido["sessionId"] = sessao
        os.write(self.escrita, json.dumps(pedido).encode("utf-8") + b"\0")
        limite = time.monotonic() + segundos
        while True:
            for msg in self._ler(limite):
                if msg.get("id") == self.proximo:
                    if "error" in msg:
                        raise RuntimeError(str(msg["error"].get("message", msg["error"]))[:120])
                    return msg.get("result") or {}
                if "method" in msg:
                    self.eventos.append(msg["method"])

    def esperar_evento(self, nome, segundos=60):
        limite = time.monotonic() + segundos
        while nome not in self.eventos:
            for msg in self._ler(limite):
                if "method" in msg:
                    self.eventos.append(msg["method"])
                    break
        self.eventos.remove(nome)

    def fechar(self):
        for fd in (self.escrita, self.leitura):
            try:
                os.close(fd)
            except OSError:
                pass
        for sinal in (signal.SIGTERM, signal.SIGKILL):  # o chromium deixa processos filhos: derruba o grupo todo
            try:
                os.killpg(self.proc.pid, sinal)
                self.proc.wait(timeout=5)
                break
            except (OSError, subprocess.TimeoutExpired):
                continue


def _capturar_com_medida(exe, url, largura, saida, perfil):
    """Abre a página na largura pedida, mede e grava o PNG da página inteira. (medida|None, altura) ou None se o pipe falhar."""
    if os.name != "posix":
        return None
    cdp = None
    try:
        cdp = _Cdp(exe, perfil)
        alvo = next(t for t in cdp.chamar("Target.getTargets").get("targetInfos", []) if t.get("type") == "page")
        sessao = cdp.chamar("Target.attachToTarget", {"targetId": alvo["targetId"], "flatten": True})["sessionId"]
        for dominio in ("Page", "Runtime"):
            cdp.chamar(f"{dominio}.enable", sessao=sessao)
        cdp.chamar("Emulation.setDeviceMetricsOverride", {"width": largura, "height": 900, "deviceScaleFactor": 1,
                                                         "mobile": False}, sessao=sessao)
        cdp.chamar("Page.navigate", {"url": url}, sessao=sessao)
        cdp.esperar_evento("Page.loadEventFired", TEMPO_CHROMIUM_S)
        cdp.chamar("Runtime.evaluate", {"expression": "new Promise(r => setTimeout(r, 500))", "awaitPromise": True},
                   sessao=sessao)
        medida = None
        res = cdp.chamar("Runtime.evaluate", {
            "expression": JS_MEDIR + f"JSON.stringify(medir(document, window, {str(largura <= LARGURA_CELULAR_MAX).lower()}, {ALVO_MINIMO_PX}))",
            "returnByValue": True}, sessao=sessao)
        try:
            valor = json.loads((res.get("result") or {}).get("value") or "")
            medida = valor if isinstance(valor, dict) else None
        except ValueError:
            medida = None
        altura = min(max(int((medida or {}).get("altura") or 0), 900), 8000)
        foto = cdp.chamar("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": True,
                                                    "clip": {"x": 0, "y": 0, "width": largura, "height": altura, "scale": 1}},
                          sessao=sessao)
        saida.parent.mkdir(parents=True, exist_ok=True)
        saida.write_bytes(base64.b64decode(foto["data"]))
        return medida, altura
    except Exception:
        return None
    finally:
        if cdp:
            cdp.fechar()


def _limpo(texto):
    """Texto vindo da página, seguro para imprimir (sem caractere de controle)."""
    return re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", str(texto))[:60]


def _falhas(m, largura):
    falhas = []
    tela, conteudo = int(m.get("largura") or largura), int(m.get("conteudo") or 0)
    if conteudo > tela + 1:
        falhas.append(f"rolagem lateral na página: o conteúdo tem {conteudo} px e a tela {tela} px "
                      "(quadro largo rola dentro do próprio quadro, com a 1ª coluna fixa)")
    for c in m.get("cortados") or []:
        falhas.append(f'texto cortado com "…": <{_limpo(c.get("tag"))}> "{_limpo(c.get("texto"))}"')
    if largura <= LARGURA_CELULAR_MAX:
        for a in m.get("pequenos") or []:
            falhas.append(f'alvo de toque menor que {ALVO_MINIMO_PX} px: <{_limpo(a.get("tag"))}> "{_limpo(a.get("texto"))}" ({_limpo(a.get("w"))}x{_limpo(a.get("h"))} px)')
    return falhas


def _saida_recusada(saida, pasta_padrao):
    """Motivo para recusar o destino da imagem, ou None. Só *.png em ~/.claude/state/shots, na área de teste (~/testes)
    ou na pasta do projeto atual, e nunca por cima de um arquivo existente que não seja PNG (o comando apaga o destino antes de capturar)."""
    if saida.suffix.lower() != ".png":
        return f"A imagem tem de terminar em .png (recebi {saida.name}). Use por exemplo shot-390.png."
    dentro = False
    for base in filter(None, (pasta_padrao.resolve(), kit_area.raiz_segura(), Path.cwd().resolve())):
        try:
            saida.relative_to(base)
            dentro = True
        except ValueError:
            pass
    if not dentro:
        return (f"Não gravo a imagem em {saida}: só dentro de {pasta_padrao}, da área de teste (`kit area criar`) ou da "
                "pasta do projeto atual. Sem o último argumento, ela vai para a primeira.")
    if saida.is_dir():
        return f"{saida} é uma pasta; informe um arquivo .png."
    if saida.exists():
        try:
            with saida.open("rb") as f:
                eh_png = f.read(8) == b"\x89PNG\r\n\x1a\n"
        except OSError:
            eh_png = False
        if not eh_png:
            return f"{saida} já existe e não é uma imagem PNG; não vou sobrescrever. Escolha outro nome."
    return None


def cmd_shot(args):
    if not args or len(args) > 3 or args[0].startswith("-"):
        print("Uso: kit shot <url> [largura] [saida.png]   (largura padrão 390; compare também em 1280)", file=sys.stderr)
        return 2
    url, motivo = _url_da_pagina(args[0])
    if not url:
        print(motivo, file=sys.stderr)
        return 2
    try:
        largura = int(args[1]) if len(args) > 1 else LARGURA_PADRAO
    except ValueError:
        largura = 0
    if not 200 <= largura <= 4000:
        print("Largura deve ser um número de pixels entre 200 e 4000 (390 celular, 1280 computador).", file=sys.stderr)
        return 2
    pasta_padrao = Path.home() / ".claude" / "state" / "shots"
    if len(args) > 2:
        saida = Path(args[2]).expanduser().resolve()
        erro = _saida_recusada(saida, pasta_padrao)
        if erro:
            print(erro, file=sys.stderr)
            return 2
    else:  # sem destino: pasta de estado do kit, nunca a pasta do projeto do cliente
        pasta_padrao.mkdir(parents=True, exist_ok=True)
        saida = (pasta_padrao / f"shot-{largura}.png").resolve()
    exe = achar_chromium()
    if not exe:
        print(ORIENTACAO_CHROMIUM, file=sys.stderr)
        return 3
    medida, altura, r = None, 2000, None
    pasta = tempfile.mkdtemp(prefix="kit-shot-")
    try:
        if saida.exists():
            saida.unlink()
        feito = _capturar_com_medida(exe, url, largura, saida, str(Path(pasta) / "perfil"))
        if feito and saida.is_file():
            medida, altura = feito
        else:  # sem o pipe de depuração: captura simples da janela, sem medida
            try:
                saida.parent.mkdir(parents=True, exist_ok=True)
                r = _chromium(exe, f"--window-size={largura},{altura}", "--virtual-time-budget=15000",
                              f"--screenshot={saida}", url, perfil=str(Path(pasta) / "perfil-captura"))
            except (OSError, subprocess.TimeoutExpired) as e:
                print(f"O chromium não terminou a captura ({type(e).__name__}).", file=sys.stderr)
                return 3
    finally:
        shutil.rmtree(pasta, ignore_errors=True)
    if not saida.is_file() or saida.stat().st_size == 0:
        print("O chromium não gerou a imagem. Confira se o endereço abre no navegador."
              + (f" Detalhe: {r.stderr.strip().splitlines()[-1][:160]}" if r is not None and r.stderr.strip() else ""),
              file=sys.stderr)
        return 3
    print(f"Captura: {saida} ({largura}x{altura} px)")
    if medida is None:
        print(f"MEDIDA: indisponível (confira à mão em {largura} px: rolagem lateral, texto cortado e alvos de toque).")
        return 0
    falhas = _falhas(medida, largura)
    if falhas:
        print(f"FALHOU em {largura} px:")
        for f in falhas:
            print(f"  - {f}")
        return 1
    print(f"Medida em {largura} px: ok (sem rolagem lateral, sem texto cortado"
          + (f", alvos de toque de {ALVO_MINIMO_PX} px ou mais)." if largura <= LARGURA_CELULAR_MAX else "; alvo de toque só se mede no celular)."))
    return 0


# ---- kit env: ver um .env sem expor segredo ----
# Só mostra o valor que tem exatamente a cara esperada para a chave; qualquer outro sai "(preenchida)".
def _um_de(*nomes):
    return re.compile("|".join(map(re.escape, nomes)))


_HOST = r"(?:localhost|\d{1,3}(?:\.\d{1,3}){3}|[a-z][a-z0-9-]{0,40}(?:\.[a-z0-9-]{1,40}){0,5})"
_CACHE = _um_de("array", "database", "dynamodb", "failover", "file", "memcached", "null", "octane", "redis")
ENV_VISIVEIS = {
    "APP_ENV": _um_de("production", "staging", "local", "testing", "development", "homolog"),
    "APP_DEBUG": _um_de("true", "false"),
    "APP_URL": re.compile(r"https?://" + _HOST + r"(?::\d{1,5})?/?"),
    "APP_LOCALE": re.compile(r"[a-z]{2}(?:[_-][A-Z]{2})?"),
    "APP_TIMEZONE": re.compile(r"UTC|[A-Z][a-z]{2,10}/[A-Z][A-Za-z_]{2,20}"),
    "DB_CONNECTION": _um_de("mysql", "mariadb", "pgsql", "sqlite", "sqlsrv"),
    "DB_HOST": re.compile(_HOST),
    "DB_PORT": re.compile(r"\d{2,5}"),
    "CACHE_STORE": _CACHE,
    "CACHE_DRIVER": _CACHE,
    "QUEUE_CONNECTION": _um_de("sync", "database", "redis", "sqs", "beanstalkd", "null"),
    "SESSION_DRIVER": _um_de("file", "cookie", "database", "memcached", "redis", "dynamodb", "array"),
    "FILESYSTEM_DISK": _um_de("local", "public", "s3"),
    "BROADCAST_CONNECTION": _um_de("reverb", "pusher", "ably", "redis", "log", "null"),
    "MAIL_MAILER": _um_de("smtp", "sendmail", "ses", "mailgun", "postmark", "resend", "log", "array", "failover"),
    "LOG_CHANNEL": _um_de("stack", "single", "daily", "syslog", "stderr", "errorlog", "null"),
    "LOG_LEVEL": _um_de("debug", "info", "notice", "warning", "error", "critical", "alert", "emergency"),
}
_ENV_LINHA = re.compile(r"\s*(?:export\s+)?([A-Za-z_]\w{0,63})\s*=[ \t]*(.*)")
_ENV_VALOR = re.compile(r"""(?:"([^"\\`]*)"|'([^'\\`]*)'|([^\s"'\\`#]*))\s*(?:(?:^|(?<=\s)|(?<=["']))#.*)?""")
_ENV_CORTE = "(parei aqui: valor com várias linhas ou formato incomum; o resto do arquivo fica oculto)"


def linhas_do_env(texto):
    """["CHAVE=valor" ou "CHAVE=(preenchida|vazia)"]. Na primeira linha que não dá para entender com certeza, para:
    o que vem depois pode ser a continuação de um segredo."""
    saida = []
    for linha in re.split(r"\r\n|\n|\r", texto):
        if not linha.strip() or linha.lstrip().startswith("#"):
            continue
        m = _ENV_LINHA.fullmatch(linha)
        if not m:
            return saida + [_ENV_CORTE]
        chave, bruto = m.group(1), m.group(2).strip()
        if chave != chave.upper():
            chave = "(chave em minúsculas)"
        v = _ENV_VALOR.fullmatch(bruto)
        if not v:
            simples = re.fullmatch(r"[^\"'`\\]+", bruto) and "-----BEGIN" not in bruto  # ex.: senha com espaço ou #
            saida.append(f"{chave}=(preenchida)")
            if simples:
                continue
            return saida + [_ENV_CORTE]
        valor = next((g for g in v.groups() if g is not None), "")
        if "-----BEGIN" in valor:
            return saida + [f"{chave}=(preenchida)", _ENV_CORTE]
        if not valor:
            saida.append(f"{chave}=(vazia)")
        elif chave in ENV_VISIVEIS and ENV_VISIVEIS[chave].fullmatch(valor):
            saida.append(f"{chave}={valor}")
        else:
            saida.append(f"{chave}=(preenchida)")
    return saida


def cmd_env(args):
    if len(args) != 1:
        print("uso: kit env <arquivo .env>", file=sys.stderr)
        return 2
    arq = Path(args[0]).expanduser()
    if not re.fullmatch(r"\.env(\.[\w-]+)*", arq.name):
        print("kit env só abre arquivo .env (ou .env.<ambiente>).", file=sys.stderr)
        return 2
    try:
        texto = arq.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        print(f"não consegui abrir {arq}: {e.strerror}", file=sys.stderr)
        return 1
    print("\n".join(linhas_do_env(texto)) or "(sem chaves)")
    return 0


USO_AREA = "uso: kit area criar <projeto> <assunto> | kit area listar | kit area fechar <projeto> <nome da pasta>"


def _listar_areas():
    abertas = kit_area.abertas()
    for projeto, nome, caminho in abertas:
        tamanho, dias = kit_area.medir(caminho)
        aviso = f"  (mais de {kit_area.DIAS_SOBRA} dias)" if dias > kit_area.DIAS_SOBRA else ""
        print(f"{projeto:14} {nome:36} {tamanho / 1e6:8.0f} MB  {dias} dia(s){aviso}")
    if not abertas:
        print("Nenhuma área de teste aberta.")
    return 0


def _fechar_area(projeto, assunto):
    apagadas, atalhos, falhas = kit_area.fechar(projeto, assunto)
    for p in apagadas:
        print(f"apagado: {p.as_posix()}")
    for p in atalhos:
        print(f"é um atalho (link), não mexo: {p.as_posix()}", file=sys.stderr)
    for caminho, motivo in falhas[:10]:
        print(f"não consegui apagar {caminho}: {motivo}", file=sys.stderr)
    if len(falhas) > 10:
        print(f"... e mais {len(falhas) - 10}", file=sys.stderr)
    return 1 if atalhos or falhas else 0


def cmd_area(args):
    try:
        if args[:1] == ["criar"] and len(args) == 3:
            print(kit_area.criar(args[1], args[2]).as_posix())  # barra normal: o caminho vale no Git Bash do Windows
            return 0
        if args == ["listar"]:
            return _listar_areas()
        if args[:1] == ["fechar"] and len(args) == 3:
            return _fechar_area(args[1], args[2])
    except (kit_area.Recusa, OSError) as e:
        print(f"kit area: {e}", file=sys.stderr)
        return 1
    print(USO_AREA, file=sys.stderr)
    return 2


COMANDOS = {"onde": cmd_onde, "projetos": cmd_projetos, "pendencias": cmd_pendencias, "conferir": cmd_conferir,
            "iniciar": cmd_iniciar, "apelido": cmd_apelido, "frente": cmd_frente, "concluir": cmd_concluir, "migrar": cmd_migrar, "shot": cmd_shot,
            "env": cmd_env, "area": cmd_area}


def main(argv):
    if not argv or argv[0] not in COMANDOS:
        print(__doc__.strip())
        return 0 if not argv else 2
    return COMANDOS[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
