#!/usr/bin/env python3
"""Mapa dos projetos: pasta de desenvolvimento, pasta de produção, site (nginx) e apelidos.
Configuração em ~/.config/kit/config.json (ou na variável KIT_CONFIG). Sem arquivo, usa os padrões.
Nada é guardado em cache: o mapa é montado de novo a cada chamada (são poucas pastas)."""
import hashlib
import json
import os
import re
import time
from pathlib import Path

from kit_situacao import GENERICAS, frentes_do_indice, ler, lista, norm, resumo_modelo

PADRAO = {
    "dev": "~/dev",       # pasta com um projeto por subpasta
    "prod": "",           # pasta-mãe dos sites em produção ("" = sem produção nesta máquina)
    "extras": [],         # outras pastas de projeto, fora de dev e prod
    "nginx": ["/etc/nginx/conf.d", "/etc/nginx/sites-enabled"],
    "diario_pedido_texto": False,   # true: o diário guarda até 160 caracteres do pedido; false: só o evento
}
TEMPO_COMMIT = 2.0  # segundos por `git log`; quem não pode esperar passa um `prazo`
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


def pastas_dev(cfg=None):
    """Pastas de desenvolvimento (subpastas de dev e extras), sem produção. Barato: só lista pastas, não lê situação."""
    cfg = cfg or config()
    prod = Path(cfg["prod"]).expanduser().resolve() if cfg.get("prod") else None
    achadas = _subpastas(cfg.get("dev")) + [Path(x).expanduser() for x in cfg.get("extras") or []]
    return [p for p in achadas if p.is_dir() and not (prod and (p.resolve() == prod or prod in p.resolve().parents))]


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


def _chave_repositorio(url):
    """Resumo (hash) do endereço do repositório, sem esquema, usuário, senha, porta nem '.git'. O endereço em si
    nunca sai desta função: pode ter credencial."""
    u = re.sub(r"^[a-z][a-z0-9+.-]*://", "", url.strip().lower())
    u = re.sub(r"^[^@/]*@", "", u)
    u = re.sub(r":\d+(?=/)", "", u).replace(":", "/", 1)
    u = re.sub(r"(\.git)?/*$", "", u)
    return hashlib.sha256(u.encode("utf-8", "replace")).hexdigest() if u else None


def _git_da_pasta(pasta):
    """(copia, chave do repositório): copia = '.git' é arquivo (cópia de trabalho do git). A chave vem do
    endereço do remoto em .git/config, ou None se não houver."""
    git = Path(pasta) / ".git"
    if git.is_file():
        return True, None
    try:
        with open(git / "config", encoding="utf-8", errors="replace") as f:
            linhas = f.read(65536).splitlines()
    except OSError:
        return False, None
    secao, urls = "", {}
    for ln in linhas:
        m = re.match(r"\s*\[\s*(.*?)\s*\]\s*$", ln)
        if m:
            secao = m.group(1)
            continue
        m = re.match(r"\s*url\s*=\s*(\S.*?)\s*$", ln, re.I)
        if m and secao.lower().startswith("remote "):
            urls.setdefault(secao, m.group(1))
    if not urls:
        return False, None
    return False, _chave_repositorio(urls.get('remote "origin"') or urls[sorted(urls)[0]])


def _data(valor):
    """'AAAA-MM-DD' no começo do texto, ou ''."""
    m = re.match(r"\d{4}-\d\d-\d\d(?!\d)", str(valor or "").strip())
    return m.group(0) if m else ""


def _ultimo_commit(pasta, prazo=None):
    """'AAAA-MM-DD' do último commit (HEAD) do repositório cuja raiz é `pasta`; '' se não der para saber (sem .git,
    sem git, git lento ou recusado). Só leitura. Sem .git na pasta não sobe para o repositório de cima."""
    tempo = TEMPO_COMMIT if prazo is None else min(TEMPO_COMMIT, prazo - time.monotonic())
    if tempo <= 0 or not (Path(pasta) / ".git").exists():
        return ""
    from kit_diario import GitLento, _rodar_git
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR")}
    try:
        rc, saida = _rodar_git(["-C", str(pasta), "log", "-1", "--no-show-signature", "--format=%cs"], tempo, env)
    except (OSError, GitLento):
        return ""
    return _data(saida.decode("ascii", "replace")) if rc == 0 else ""


def anotacao_vencida(p, prazo=None):
    """(data da anotação, data do commit, "na produção" ou "no dev") quando há commit depois do `atualizado:` mais
    novo do projeto (índice e frentes); senão None. Sem data válida ou sem commit conhecido: None."""
    if not p["info"]:
        return None
    infos = [p["info"]] + [f["info"] for f in p["frentes"] if f["info"]]
    anotada = max(_data(i["campos"].get("atualizado")) for i in infos)
    if not anotada:
        return None
    commits = [(_ultimo_commit(pasta, prazo), onde) for pasta, onde in ((p["prod"], "na produção"), (p["dev"], "no dev"))
               if pasta]
    data, onde = max(commits, key=lambda c: c[0], default=("", ""))
    return (anotada, data, onde) if data > anotada else None


def aviso_vencida(p, prazo=None):
    """A linha de aviso para mostrar junto da situação do projeto, ou ''."""
    v = anotacao_vencida(p, prazo)
    return (f"[kit] {p['nome']}: anotação de {v[0]} desatualizada (commit de {v[1]} {v[2]}). "
            "Confira o git log antes de informar.") if v else ""


def projetos(cfg=None):
    """Lista de projetos: dict com nome, dev, prod, sites, situacao (caminho ou None), info, apelidos, frentes,
    copia (cópia de trabalho do git) e mesmo_repo (nomes de outros clones do mesmo repositório)."""
    cfg = cfg or config()
    devs = {chave(p.name): p for p in _subpastas(cfg.get("dev"))}
    for extra in cfg.get("extras") or []:
        p = Path(extra).expanduser()
        if p.is_dir():
            devs.setdefault(chave(p.name), p)
    prods = {chave(p.name): p for p in _subpastas(cfg.get("prod"))}
    sites = _sites(cfg, prods) if prods else {}
    out, repos = [], {}
    for k in sorted(set(devs) | set(prods)):
        dev, prod = devs.get(k), prods.get(k)
        base = dev or prod
        sit = base / "docs/situacao.md"
        info = ler(sit) if sit.is_file() else None
        copia, repo = _git_da_pasta(dev) if dev else (False, None)
        apelidos = {base.name, base.name.replace("-", " ").replace("_", " ")}
        if info and not copia:  # a cópia de trabalho herdaria os apelidos do original: só atende pelo próprio nome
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
                    "situacao": sit if info else None, "info": info, "apelidos": apelidos, "frentes": frentes,
                    "copia": copia, "mesmo_repo": []})
        if repo:
            repos.setdefault(repo, []).append(out[-1])
    for grupo in repos.values():
        for p in grupo:
            p["mesmo_repo"] = [q["nome"] for q in grupo if q is not p]
    return out


def _casa(apelido, texto_norm):
    """Apelido aparece como palavra inteira? 'meu projeto' casa com 'meuprojeto', 'meu-projeto' e 'meu projeto'."""
    partes = [x for x in re.split(r"[-_\s]+", norm(apelido).strip()) if x]
    if not partes or len("".join(partes)) < 3:
        return False
    padrao = r"[-_\s]?".join(re.escape(x) for x in partes)
    return re.search(rf"(?<![a-z0-9]){padrao}(?![a-z0-9])", texto_norm) is not None


# Começo de texto que o Claude Code entrega ao hook mas não foi o dono quem escreveu (outro agente, tarefa em
# segundo plano, lembrete do sistema). Só vale no começo: fala do dono com um destes textos no meio segue valendo.
COMECO_QUE_NAO_E_DO_DONO = ("another claude session sent a message", "<task-notification", "<cross-session-message",
                            "<system-reminder", "[system notification")
LIMITE_LINHA_CURTA = 350


def fala_do_dono(texto):
    """False se o texto começa como mensagem de outro agente ou do sistema (e não deve acionar o hook)."""
    return not str(texto or "").lstrip().lower().startswith(COMECO_QUE_NAO_E_DO_DONO)


def citados(texto, lista_projetos):
    """Projetos citados no texto pelo nome da pasta ou por um apelido (palavra inteira, sem acento).
    Palavras comuns demais (GENERICAS) não contam como apelido de projeto.
    Devolve (achados, ambiguos): achados = [(projeto, [frentes citadas])];
    ambiguos = {apelido: [nomes]} quando o apelido que casou serve para mais de um projeto e nenhum deles foi
    decidido por outro apelido só seu. Apelidos que só diferem em espaço ou hífen ('meuapp' e
    'meu app') contam como o mesmo."""
    t = norm(texto)
    casou = {}
    for p in lista_projetos:
        aps = {norm(a) for a in p["apelidos"] if norm(a) not in GENERICAS and _casa(a, t)}
        if aps:
            casou[p["nome"]] = (p, aps)
    donos, escrito = {}, {}
    for nome, (_, aps) in casou.items():
        for a in aps:
            k = chave(a)
            donos.setdefault(k, set()).add(nome)
            if k not in escrito or (len(a), a) < (len(escrito[k]), escrito[k]):
                escrito[k] = a
    decididos = {nome for nome, (_, aps) in casou.items() if any(len(donos[chave(a)]) == 1 for a in aps)}
    # 'x' e 'xv2' no mesmo pedido: o nome da pasta de um já foi dito por inteiro e é só dele, então o 'x'
    # que sobrou é o outro (sozinho, 'x' continua ambíguo).
    pelo_nome = {nome for nome, (_, aps) in casou.items()
                 if any(norm(a) == norm(nome) and len(donos[chave(a)]) == 1 for a in aps)}
    for nome, (_, aps) in casou.items():
        if nome not in decididos and any(norm(a) == norm(nome) for a in aps):
            if donos[chave(nome)] - {nome} <= pelo_nome:
                decididos.add(nome)
    achados = []
    for nome, (p, _) in casou.items():
        if nome in decididos:
            fr = [f for f in p["frentes"] if any(_casa(a, t) for a in f["apelidos"])]
            achados.append((p, fr))
    ambiguos = {escrito[k]: sorted(ns) for k, ns in donos.items() if len(ns) > 1 and not (ns & decididos)}
    return achados, ambiguos


def faixa_falta(frente):
    """'docs/frentes/x.md l.12-18' (onde está o Falta) ou só o caminho se não houver seção."""
    from kit_situacao import secao
    rel = f"docs/frentes/{frente['nome']}.md"
    if not frente["info"]:
        return f"{rel} (arquivo não existe)"
    f = secao(frente["info"], "Falta")
    return f"{rel} l.{f[0]}-{f[1]}" if f else rel


def linha_curta(p, frentes_citadas=()):
    """Uma linha de até LIMITE_LINHA_CURTA caracteres para o hook: nome, pasta, onde parou, UMA frente e 'mais N'.
    O resumo sai quando é o texto-modelo (ou se faltar espaço)."""
    def monta(resumo):
        partes = [f"[kit] {p['nome']}"]
        if p["dev"]:
            partes.append(f"dev {curto(p['dev'])}")
        if p["prod"]:
            partes.append(f"prod {curto(p['prod'])}")
        if p["info"]:
            c = p["info"]["campos"]
            partes.append(f"parou em {c.get('atualizado', '?')} ({c.get('status', '?')})"
                          + (f": {resumo}" if resumo else ""))
            citadas = list(frentes_citadas)
            fila = citadas + [f for f in p["frentes"] if f["status"] != "concluido" and f not in citadas]
            if fila:
                f = fila[0]
                partes.append(f"frente {f['nome']} ({f['status']}, Falta em {faixa_falta(f)})"
                              + (f" e mais {len(fila) - 1}" if len(fila) > 1 else ""))
        else:
            partes.append("sem docs/situacao.md")
        if p.get("mesmo_repo"):
            partes.append("mesmo repositório: " + ", ".join(p["mesmo_repo"]))
        return " · ".join(partes)

    resumo = ""
    if p["info"] and not resumo_modelo(p["info"]["campos"].get("resumo")):
        resumo = " ".join(str(p["info"]["campos"].get("resumo") or "").split())
    for texto in (monta(resumo), monta("")):
        if len(texto) <= LIMITE_LINHA_CURTA:
            return texto
    return texto[:LIMITE_LINHA_CURTA - 1] + "…"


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
    if p.get("mesmo_repo"):
        partes.append("mesmo repositório: " + ", ".join(p["mesmo_repo"]))
    return " · ".join(partes)
