#!/usr/bin/env python3
"""Mapa dos projetos: pasta de desenvolvimento, pasta de produção, site (nginx) e apelidos.
Configuração em ~/.config/kit/config.json (ou na variável KIT_CONFIG). Sem arquivo, usa os padrões.
Nada é guardado em cache: o mapa é montado de novo a cada chamada (são poucas pastas)."""
import json
import os
import re
from pathlib import Path

from kit_situacao import GENERICAS, frentes_do_indice, ler, lista, norm

PADRAO = {
    "dev": "~/dev",       # pasta com um projeto por subpasta
    "prod": "",           # pasta-mãe dos sites em produção ("" = sem produção nesta máquina)
    "extras": [],         # outras pastas de projeto, fora de dev e prod
    "nginx": ["/etc/nginx/conf.d", "/etc/nginx/sites-enabled"],
}
IGNORAR = {"backups", "backup", "docs", "logs", "html", "node_modules", "arquivo", "__pycache__", "vendor"}


def config():
    cfg = dict(PADRAO)
    arq = Path(os.environ.get("KIT_CONFIG") or "~/.config/kit/config.json").expanduser()
    try:
        dados = json.loads(arq.read_text(encoding="utf-8"))
        if isinstance(dados, dict):
            cfg.update(dados)
    except (OSError, ValueError):
        pass
    return cfg


def chave(nome):
    """Chave de comparação: 'Meu-Projeto' e 'meuprojeto' viram a mesma coisa."""
    return re.sub(r"[^a-z0-9]", "", norm(nome))


def curto(p):
    s, h = str(p), str(Path.home())
    return "~" + s[len(h):] if s.startswith(h + os.sep) or s == h else s


def _subpastas(raiz):
    if not raiz:
        return []
    r = Path(raiz).expanduser()
    if not r.is_dir():
        return []
    return [p for p in sorted(r.iterdir()) if p.is_dir() and p.name not in IGNORAR
            and not p.name.startswith(".") and ".bak" not in p.name and not p.name.endswith("-bak")]


def _sites(cfg, prods):
    """{chave do projeto: [domínio, ...]} lendo root/alias dos arquivos do nginx (só leitura)."""
    out = {}
    for d in cfg.get("nginx") or []:
        pasta = Path(d).expanduser()
        if not pasta.is_dir():
            continue
        for arq in sorted(pasta.iterdir()):
            if not arq.is_file() or ".bak" in arq.name:
                continue
            try:
                txt = arq.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            nomes = [n for m in re.finditer(r"server_name\s+([^;]+);", txt) for n in m.group(1).split()
                     if n != "_" and not n.startswith("~")]
            for m in re.finditer(r"\b(?:root|alias)\s+([^;\s]+)\s*;", txt):
                alvo = m.group(1).rstrip("/")
                for k, p in prods.items():
                    if alvo == str(p) or alvo.startswith(str(p) + "/"):
                        for n in nomes[:1]:
                            if n not in out.setdefault(k, []):
                                out[k].append(n)
    return out


def projetos(cfg=None):
    """Lista de projetos: dict com nome, dev, prod, sites, situacao (caminho ou None), info, apelidos, frentes."""
    cfg = cfg or config()
    devs = {chave(p.name): p for p in _subpastas(cfg.get("dev"))}
    for extra in cfg.get("extras") or []:
        p = Path(extra).expanduser()
        if p.is_dir():
            devs.setdefault(chave(p.name), p)
    prods = {chave(p.name): p for p in _subpastas(cfg.get("prod"))}
    sites = _sites(cfg, prods) if prods else {}
    out = []
    for k in sorted(set(devs) | set(prods)):
        dev, prod = devs.get(k), prods.get(k)
        base = dev or prod
        sit = base / "docs/situacao.md"
        info = ler(sit) if sit.is_file() else None
        apelidos = {base.name, base.name.replace("-", " ").replace("_", " ")}
        if info:
            apelidos |= set(lista(info["campos"].get("apelidos")))
        frentes = []
        if info:
            for nome, status, resumo in frentes_do_indice(info):
                arq = base / "docs/frentes" / f"{nome}.md"
                finfo = ler(arq) if arq.is_file() else None
                ap = {nome, nome.replace("-", " ")}
                if finfo:
                    ap |= set(lista(finfo["campos"].get("apelidos")))
                frentes.append({"nome": nome, "status": status, "resumo": resumo, "arquivo": arq,
                                "info": finfo, "apelidos": ap})
        out.append({"nome": base.name, "dev": dev, "prod": prod, "sites": sites.get(k, []),
                    "situacao": sit if info else None, "info": info, "apelidos": apelidos, "frentes": frentes})
    return out


def _casa(apelido, texto_norm):
    """Apelido aparece como palavra inteira? 'meu projeto' casa com 'meuprojeto', 'meu-projeto' e 'meu projeto'."""
    partes = [x for x in re.split(r"[-_\s]+", norm(apelido).strip()) if x]
    if not partes or len("".join(partes)) < 3:
        return False
    padrao = r"[-_\s]?".join(re.escape(x) for x in partes)
    return re.search(rf"(?<![a-z0-9]){padrao}(?![a-z0-9])", texto_norm) is not None


def citados(texto, lista_projetos):
    """Projetos citados no texto pelo nome da pasta ou por um apelido (palavra inteira, sem acento).
    Palavras comuns demais (GENERICAS) não contam como apelido de projeto.
    Devolve (achados, ambiguos): achados = [(projeto, [frentes citadas])];
    ambiguos = {apelido: [nomes]} quando o único apelido que casou serve para mais de um projeto."""
    t = norm(texto)
    casou = {}
    for p in lista_projetos:
        aps = {norm(a) for a in p["apelidos"] if norm(a) not in GENERICAS and _casa(a, t)}
        if aps:
            casou[p["nome"]] = (p, aps)
    contagem = {}
    for _, aps in casou.values():
        for a in aps:
            contagem[a] = contagem.get(a, 0) + 1
    achados, ambiguos = [], {}
    for nome, (p, aps) in casou.items():
        unicos = [a for a in aps if contagem[a] == 1]
        if unicos:
            fr = [f for f in p["frentes"] if any(_casa(a, t) for a in f["apelidos"])]
            achados.append((p, fr))
        else:
            for a in aps:
                ambiguos.setdefault(a, []).append(nome)
    return achados, ambiguos


def faixa_falta(frente):
    """'docs/frentes/x.md l.12-18' (onde está o Falta) ou só o caminho se não houver seção."""
    from kit_situacao import secao
    rel = f"docs/frentes/{frente['nome']}.md"
    if not frente["info"]:
        return f"{rel} (arquivo não existe)"
    f = secao(frente["info"], "Falta")
    return f"{rel} l.{f[0]}-{f[1]}" if f else rel


def linha(p, frentes_citadas=()):
    """Uma linha objetiva sobre o projeto, para o hook e para `kit onde`."""
    partes = [f"[kit] {p['nome']}"]
    if p["dev"]:
        partes.append(f"dev {curto(p['dev'])}")
    if p["prod"]:
        partes.append(f"prod {curto(p['prod'])}" + (f" ({', '.join(p['sites'])})" if p["sites"] else ""))
    if p["info"]:
        c = p["info"]["campos"]
        partes.append(f"situação {curto(p['situacao'])}: {c.get('status', '?')}, {c.get('atualizado', '?')}"
                      + (f" - {c['resumo']}" if c.get("resumo") else ""))
        mostrar = list(frentes_citadas) or [f for f in p["frentes"] if f["status"] != "concluido"][:4]
        if mostrar:
            partes.append("frentes: " + "; ".join(f"{f['nome']} ({f['status']}, Falta em {faixa_falta(f)})"
                                                   for f in mostrar))
    else:
        partes.append("sem docs/situacao.md")
    return " · ".join(partes)
