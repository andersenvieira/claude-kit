#!/usr/bin/env python3
"""Cérebro da VPS — Grafo: inventário (projetos, bancos, vhosts, serviços, cron, ESTADO, sessões),
busca e vizinhos. Ver cerebro.py para a CLI completa."""
import json
import os
import re
import subprocess
import time
import unicodedata
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from cerebro_config import config, fuso, CANAIS_COM_LINK, CANAIS_TEXTO_PURO

FUSO = fuso()
_CFG = config()
DIR = Path(_CFG["docs_dir"]).expanduser()
GRAFO_JSON = DIR / "grafo.json"
GRAFO_VAR = Path(_CFG["var_dir"]).expanduser() / "cerebro/grafo.json"
KANBAN_JSON = DIR / "kanban.json"
KANBAN_VAR = Path(_CFG["var_dir"]).expanduser() / "cerebro/kanban.json"
AUTO_TOPK = 3      # relaciona_auto: até N vizinhos por ESTADO
AUTO_MIN = 0.10    # relaciona_auto: cosseno mínimo (TF-IDF)
_STOP = set("""a o e de da do das dos em no na nos nas um uma para por com sem que se ao aos as os ou mas foi ser sao
nao sim ja so mais menos como esta este isso esse sua seu ele ela vai tem ter fica ficou feito falta antes depois sobre
ate entre quando onde cada todo toda todos tudo pelo pela muito""".split())
IGNORAR_PASTAS = {"backups", "docs", "logs", "html", "__pycache__", "node_modules", ".git", "arquivo"}


def _norm(s):
    s = unicodedata.normalize("NFD", str(s or "").lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def _rel_home(p):
    s = str(p)
    h = str(Path.home())
    return "~" + s[len(h):] if s.startswith(h) else s


def _arquivo_ignorado(nome):
    """Nome de arquivo/pasta que qualquer varredura do grafo deve pular: backup ou arquivado."""
    return ".bak" in nome or ".antes-" in nome


def _linhas_cron_validas(linhas):
    """De um crontab/cron.d, gera (indice 1-based, linha) ignorando vazias, comentários e VAR=valor."""
    for i, ln in enumerate(linhas, 1):
        s = ln.strip()
        if not s or s.startswith("#") or "=" in s.split()[0]:
            continue
        yield i, s


def _ler_crontab_usuario():
    """`crontab -l` do usuário atual (só leitura). Lista vazia se falhar, não houver crontab ou der timeout."""
    try:
        r = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return []
    if r.returncode != 0:
        return []
    return r.stdout.splitlines()


def _abertura_do_codigo(codigo):
    """Timestamp da abertura lido do código CVR-YYYYMMDD-HHMM-NN (fuso do config); None se não casar."""
    m = re.match(r"CVR-(\d{8})-(\d{4})-", codigo or "")
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M").replace(tzinfo=FUSO).timestamp()
    except ValueError:
        return None


def _incidentes_decisoes(db=None, limite=30):
    """Incidentes abertos da tabela `decisoes` (sqlite, só leitura) → cartões para 'fazendo'."""
    import sqlite3
    p = db or os.environ.get("PAINEL_DB") or config()["painel_db"]
    cartoes = []
    try:
        con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
        try:
            cur = con.execute(
                "SELECT id, ts, origem, projeto, estado, assinatura, gravidade, titulo, resumo, "
                "status, silencio_ate, contagem, codigo FROM decisoes WHERE status = 'aberta' "
                "ORDER BY ts DESC LIMIT ?",
                (limite,),
            )
            agora = datetime.now(FUSO).timestamp()
            for (id_, ts, origem, projeto, estado, assinatura, gravidade, titulo,
                 resumo, status, silencio_ate, contagem, codigo) in cur.fetchall():
                titulo_fmt = f"{codigo} {titulo}".strip() if codigo else (titulo or "")
                # ts é regravado a cada repetição; a abertura está no código CVR-YYYYMMDD-HHMM-NN
                abertura = _abertura_do_codigo(codigo) or ts
                aberto_min = max(0, int((agora - abertura) / 60)) if abertura else 0
                urgencia = "alta" if _norm(gravidade) in ("alta", "critica") else "normal"
                cartoes.append({
                    "id": f"decisao-{id_}",
                    "assunto": titulo_fmt,
                    "titulo": titulo_fmt,
                    "projeto": projeto or "GERAL",
                    "status": "aberto",
                    "urgencia": urgencia,
                    "prioridade": "",
                    "atualizado": "",
                    "resumo": resumo or "",
                    "ultimo": "",
                    "arquivo": "",
                    "sessao_aberta": None,
                    "tipo": "incidente",
                    "dono": "claude",
                    "aprova": config()["aprovador"],
                    "aguarda": "",
                    "aberto_min": aberto_min,
                    "aberto_ts": int(abertura) if abertura else 0,
                    "codigo": codigo or "",
                    "gravidade": gravidade or "",
                    "contagem": contagem or 0,
                    "origem": "decisoes",
                })
        finally:
            con.close()
    except Exception:
        return []
    return cartoes


_TIPOS_ITIL = ("incidente", "problema", "mudanca", "requisicao")

_TIPO_ALIASES = {
    # chaves já passadas por _norm (minúsculo, sem acento)
    "incidente": "incidente",
    "problema": "problema",
    "mudanca": "mudanca",
    "requisicao": "requisicao",
    "melhoria": "requisicao",
}

_PALAVRAS_MUDANCA = ("deploy", "firewall", "ufw", "ssh", "dns", "publicar", "migra")
_PALAVRAS_PROBLEMA = ("bug", "causa", "erro", "falha", "debug")


def _tipo_itil(d):
    """Tipo ITIL do cartão: campo `tipo:` explícito (normalizado) ou dedução por palavra."""
    bruto = _norm(d.get("tipo"))
    if bruto in _TIPO_ALIASES:
        return _TIPO_ALIASES[bruto]

    txt = _norm(f"{d.get('titulo', '')} {d.get('resumo', '')} {d.get('ultimo', '')} {d.get('palavras', '')}")
    if any(p in txt for p in _PALAVRAS_MUDANCA):
        return "mudanca"
    if any(p in txt for p in _PALAVRAS_PROBLEMA):
        return "problema"
    return "requisicao"


def _tokens(txt):
    return [w for w in re.findall(r"[a-z0-9_]{3,}", _norm(txt)) if w not in _STOP and not w.isdigit()]


def relaciona_auto(docs, topk=AUTO_TOPK, minimo=AUTO_MIN):
    """docs: {stem: (cabecalho_dict, texto)} → [(a, b, score)] por semelhança TF-IDF (local, sem rede).
    Cabeçalho (assunto/titulo/palavras) pesa 3×; termo presente em >50% dos ESTADOs é ignorado."""
    import math
    from collections import Counter
    cont = {}
    for st, (d, txt) in docs.items():
        c = Counter(_tokens(txt))
        for w in _tokens(" ".join(d.get(k, "") or "" for k in ("assunto", "titulo", "palavras"))):
            c[w] += 3
        cont[st] = c
    n = len(cont)
    if n < 2:
        return []
    df = Counter(w for c in cont.values() for w in c)
    vec = {}
    for st, c in cont.items():
        v = {w: (1 + math.log(k)) * math.log(n / df[w]) for w, k in c.items() if df[w] <= n * 0.5}
        norma = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vec[st] = {w: x / norma for w, x in v.items()}
    sts = sorted(vec)
    pares = {}
    for a in sts:
        va = vec[a]
        viz = []
        for b in sts:
            if b != a:
                vb = vec[b]
                menor, maior = (va, vb) if len(va) < len(vb) else (vb, va)
                sc = sum(x * maior.get(w, 0.0) for w, x in menor.items())
                if sc >= minimo:
                    viz.append((sc, b))
        for sc, b in sorted(viz, reverse=True)[:topk]:
            pares[tuple(sorted((a, b)))] = round(sc, 3)
    return [(a, b, sc) for (a, b), sc in sorted(pares.items(), key=lambda x: -x[1])]


def ler_env_banco(caminho_env):
    """Do .env lê SOMENTE DB_CONNECTION e DB_DATABASE (nunca senha/chave)."""
    conn, db = "", ""
    try:
        linhas = Path(caminho_env).read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return None
    for ln in linhas:
        ln = ln.strip()
        if not ln or ln.startswith("#") or "=" not in ln:
            continue
        k, v = ln.split("=", 1)
        k, v = k.strip(), v.strip().strip("\"'")
        if k == "DB_CONNECTION":
            conn = v
        elif k == "DB_DATABASE":
            db = v
    if not db and not conn:
        return None
    return f"{conn}:{db}" if conn and db else (db or conn)


def monta_grafo(home=None, www=None, nginx_dir=None, systemd_dir=None, cron_fontes=None, crontab_linhas=None):
    """Varre a VPS (somente leitura, sem segredo) e devolve {'gerado_em': ..., 'nos': [...], 'arestas': [...]}."""
    home = Path(home or Path.home())
    www_cfg = www or config()["www"]
    www = Path(www_cfg).expanduser() if www_cfg else None  # "" = sem produção (Path("") seria ".")
    # conf.d/*.conf (RHEL/padrão) + sites-enabled/* (Debian/Ubuntu); nginx_dir explícito = só ele (testes)
    nginx_arqs = (sorted(Path(nginx_dir).glob("*.conf")) if nginx_dir else
                  sorted(Path("/etc/nginx/conf.d").glob("*.conf")) +
                  sorted(a for a in Path("/etc/nginx/sites-enabled").glob("*") if a.is_file()))
    systemd_dir = Path(systemd_dir or "/etc/systemd/system")

    nos = {}
    arestas = []
    arestas_set = set()

    def add_no(nid, tipo, nome, caminho="", projeto="", extra=None):
        if nid not in nos:
            d = {"id": nid, "tipo": tipo, "nome": nome, "caminho": str(caminho), "projeto": projeto}
            if extra:
                d.update(extra)
            nos[nid] = d
        return nid

    def add_aresta(de, para, rel, score=None):
        if de and para and (de, para, rel) not in arestas_set:
            arestas_set.add((de, para, rel))
            ar = {"de": de, "para": para, "rel": rel}
            if score is not None:
                ar["score"] = score
            arestas.append(ar)

    # 1. Projetos prod (subpastas de www, kit_prod e prod_extra do config) e dev (~/dev/*)
    prod_por_chave = {}
    if www and www.is_dir():
        for p in sorted(www.iterdir()):
            if p.is_dir() and p.name not in IGNORAR_PASTAS and not p.name.startswith(".") and not _arquivo_ignorado(p.name):
                nid = add_no(f"prod:{p.name}", "prod", p.name, p, p.name.upper())
                prod_por_chave[_norm(p.name).replace("-", "")] = (nid, p, p.name.upper())
    ck_cfg = _CFG.get("kit_prod") or ""
    ck_prod = Path(ck_cfg).expanduser() if ck_cfg else None
    if ck_prod and ck_prod.is_dir():
        nid = add_no("prod:claude-kit", "prod", "claude-kit", ck_prod, "CLAUDE-KIT")
        prod_por_chave["claudekit"] = (nid, ck_prod, "CLAUDE-KIT")
        prod_por_chave["claudekitpublico"] = (nid, ck_prod, "CLAUDE-KIT")
    for opt_path, proj_nome in _CFG.get("prod_extra", []):
        opt_p = Path(opt_path).expanduser()
        opt_nome = opt_p.name
        nid = add_no(f"prod:{opt_nome}", "prod", opt_nome, opt_p, proj_nome)
        prod_por_chave[_norm(opt_nome).replace("-", "")] = (nid, opt_p, proj_nome)

    dev_dir = home / "dev"
    dev_por_chave = {}
    if dev_dir.is_dir():
        for p in sorted(dev_dir.iterdir()):
            if p.is_dir() and p.name not in IGNORAR_PASTAS and not p.name.startswith(".") and not p.name.endswith("-bak") and not _arquivo_ignorado(p.name):
                proj = p.name.upper()
                nid = add_no(f"dev:{p.name}", "dev", p.name, _rel_home(p), proj)
                ch = _norm(p.name).replace("-", "")
                dev_por_chave[ch] = (nid, p, proj)
                if ch in prod_por_chave:
                    add_aresta(nid, prod_por_chave[ch][0], "dev_de")

    # 2. Bancos (.env só DB_CONNECTION/DB_DATABASE) e Logs de projetos
    for nid, p, proj in list(prod_por_chave.values()) + list(dev_por_chave.values()):
        if not p.is_dir():
            continue
        b = ler_env_banco(p / ".env")
        if b:
            bid = add_no(f"banco:{b}", "banco", b, _rel_home(p / ".env"), proj)
            add_aresta(nid, bid, "usa_banco")
        lg = p / "storage/logs/laravel.log"
        if lg.is_file():
            lid = add_no(f"log:{p.name}-laravel", "log", f"{p.name}/laravel.log", _rel_home(lg), proj)
            add_aresta(nid, lid, "loga_em")

    # 3. Nginx (conf.d/*.conf + sites-enabled/*)
    for arq in nginx_arqs:
        if _arquivo_ignorado(arq.name):
            continue
        try:
            txt = arq.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        snames = []
        for m in re.finditer(r"server_name\s+([^;]+);", txt):
            for sn in m.group(1).split():
                if sn != "_" and not sn.startswith("~"):
                    snames.append(sn.strip())
        nome_vhost = snames[0] if snames else arq.stem
        vid = add_no(f"vhost:{nome_vhost}", "vhost", nome_vhost, arq, "")
        for m in re.finditer(r"\b(?:root|alias)\s+([^;\s]+)\s*;", txt):
            alvo = m.group(1).rstrip("/")
            for pnid, pp, _ in prod_por_chave.values():
                if str(pp) in alvo or alvo in str(pp):
                    add_aresta(vid, pnid, "serve")
        for m in re.finditer(r"proxy_pass\s+([^;\s]+)\s*;", txt):
            px = m.group(1)
            pm = re.search(r":(\d+)", px)
            alvo_nome = (config().get("proxy_portas") or {}).get(pm.group(1)) if pm else None
            if alvo_nome:
                add_no(f"prod:{alvo_nome}", "prod", alvo_nome, "", alvo_nome.upper())
                add_aresta(vid, f"prod:{alvo_nome}", "serve")
        for m in re.finditer(r"(?:access_log|error_log)\s+(/var/log/[^\s;]+)", txt):
            lp = m.group(1)
            lid = add_no(f"log:{Path(lp).name}", "log", Path(lp).name, lp, "")
            add_aresta(vid, lid, "loga_em")

    # 4. Systemd (/etc/systemd/system/*.service)
    if systemd_dir.is_dir():
        for arq in sorted(systemd_dir.glob("*.service")):
            if arq.is_symlink() or _arquivo_ignorado(arq.name):
                continue
            try:
                txt = arq.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            sid = add_no(f"servico:{arq.stem}", "servico", arq.stem, arq, "")
            for m in re.finditer(r"(?:ExecStart|WorkingDirectory)=(.+)", txt):
                val = m.group(1)
                for pnid, pp, _ in list(prod_por_chave.values()) + list(dev_por_chave.values()):
                    if str(pp) in val or pp.name.lower() in val.lower():
                        add_aresta(sid, pnid, "roda")

    # 5. Cron (/etc/cron.d/* e crontab do usuário via `crontab -l`, só leitura; nunca backup .bak)
    def _agenda_cron(cid, s):
        for pnid, pp, _ in list(prod_por_chave.values()) + list(dev_por_chave.values()):
            if str(pp) in s or pp.name.lower() in s.lower():
                add_aresta(cid, pnid, "agenda")
        if "cerebro.py" in s:
            ec = add_no("estado:ESTADO_CEREBRO_VPS", "estado", "cerebro da vps", "~/docs/ESTADO_CEREBRO_VPS.md", "GERAL")
            add_aresta(cid, ec, "agenda")

    fontes_cron_d = cron_fontes if cron_fontes is not None else (
        list(Path("/etc/cron.d").glob("*")) if Path("/etc/cron.d").is_dir() else []
    )
    for fc in fontes_cron_d:
        fc = Path(fc)
        if not fc.is_file() or _arquivo_ignorado(fc.name):
            continue
        try:
            linhas = fc.read_text(encoding="utf-8", errors="ignore").splitlines()
        except OSError:
            continue
        for i, s in _linhas_cron_validas(linhas):
            cid = add_no(f"cron:{fc.name}:{i}", "cron", s[:70], f"{_rel_home(fc)}:{i}", "")
            _agenda_cron(cid, s)

    linhas_crontab = crontab_linhas if crontab_linhas is not None else _ler_crontab_usuario()
    for i, s in _linhas_cron_validas(linhas_crontab):
        cid = add_no(f"crontab:{i}", "cron", s[:70], f"crontab:{i}", "")
        _agenda_cron(cid, s)

    # 6. ESTADO_*.md (via mapa.py)
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("mapa", home / ".claude/bin/mapa.py")
        mod_mapa = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod_mapa)
        regs = mod_mapa.registros()
    except Exception:
        regs = []
    for r in regs:
        d = r.get("d") or {}
        stem = r["path"].stem
        proj = d.get("projeto", "GERAL")
        eid = add_no(
            f"estado:{stem}", "estado", d.get("assunto") or stem, _rel_home(r["path"]), proj,
            {"status": d.get("status", ""), "urgencia": d.get("urgencia", ""), "resumo": d.get("resumo", ""),
             "palavras": d.get("palavras", ""), "relaciona": d.get("relaciona", "")}
        )
        ch_p = _norm(proj).replace("-", "").replace("v2", "")
        for k, (dnid, _, _) in dev_por_chave.items():
            if ch_p and (ch_p == k or ch_p in k):
                add_aresta(eid, dnid, "trata_de")
        for k, (pnid, _, _) in prod_por_chave.items():
            if ch_p and (ch_p == k or ch_p in k):
                add_aresta(eid, pnid, "trata_de")
        for rel_est in mod_mapa.lista(d.get("relaciona")):
            add_aresta(eid, f"estado:{rel_est}", "relaciona")

    # 6b. Relação automática entre ESTADOs (TF-IDF local; o `relaciona:` manual prevalece)
    docs_auto = {}
    for r in regs:
        docs_auto.setdefault(r["path"].stem, (r.get("d") or {}, r.get("texto") or ""))
    manuais = {frozenset((a["de"], a["para"])) for a in arestas if a["rel"] == "relaciona"}
    for a, b, sc in relaciona_auto(docs_auto):
        ea, eb = f"estado:{a}", f"estado:{b}"
        if frozenset((ea, eb)) not in manuais:
            add_aresta(ea, eb, "relaciona_auto", sc)

    # 7. Sessões (~/docs/sessoes.json)
    sess_arq = home / "docs/sessoes.json"
    if sess_arq.is_file():
        try:
            sessoes = json.loads(sess_arq.read_text(encoding="utf-8"))
        except Exception:
            sessoes = []
        vistos_assunto = defaultdict(int)
        for s in sessoes:
            est_arq = s.get("estado") or ""
            stem = Path(est_arq).stem if est_arq else ""
            # guarda no grafo as sessões sem fechamento ou as 2 mais recentes de cada assunto com ESTADO
            if not stem and not s.get("sem_fechamento"):
                continue
            vistos_assunto[stem or s.get("assunto", "")] += 1
            if vistos_assunto[stem or s.get("assunto", "")] > 2 and not s.get("sem_fechamento"):
                continue
            sid_curto = s["id"][:8]
            snid = add_no(
                f"sessao:{sid_curto}", "sessao", f"{s.get('fim', '')[:10]} {s.get('titulo', '')[:45]}",
                s.get("retomar", ""), s.get("projeto", ""),
                {"sem_fechamento": bool(s.get("sem_fechamento")), "pergunta": s.get("pergunta", "")}
            )
            if stem and f"estado:{stem}" in nos:
                add_aresta(snid, f"estado:{stem}", "conversa_sobre")

    return {
        "gerado_em": datetime.now(FUSO).isoformat(timespec="seconds"),
        "nos": sorted(nos.values(), key=lambda x: (x["tipo"], x["nome"])),
        "arestas": arestas,
    }


def _salva_json(dados, arq_home, arq_var):
    DIR.mkdir(parents=True, exist_ok=True)
    txt = json.dumps(dados, ensure_ascii=False, indent=2)
    arq_home.write_text(txt, encoding="utf-8")
    try:
        arq_var.parent.mkdir(parents=True, exist_ok=True)
        arq_var.write_text(txt, encoding="utf-8")
    except OSError:
        pass


def cmd_inventario(a):
    import cerebro_kanban  # import tardio: evita ciclo (kanban importa deste módulo no topo)
    g = monta_grafo()
    _salva_json(g, GRAFO_JSON, GRAFO_VAR)
    kb = cerebro_kanban.monta_kanban()
    _salva_json(kb, KANBAN_JSON, KANBAN_VAR)
    print(f"inventário: {len(g['nos'])} nós, {len(g['arestas'])} arestas → {GRAFO_JSON}")
    print(f"kanban: {kb['resumo']} → {KANBAN_JSON}")


def _formata_no(n, canal):
    """Uma linha de resultado, formatada conforme o canal (R6b, PLANO_ASSISTENTE_CANAL T1):
    web (navegador/link) destaca o caminho como link local; rdp/telegram/voz (sem arquivo
    útil no canal) saem em texto puro; vscode local ou sem --canal mantém o formato de sempre."""
    proj = f" [{n['projeto']}]" if n.get("projeto") else ""
    st = f" ({n['status']})" if n.get("status") else ""
    caminho = n.get("caminho", "")
    if canal in CANAIS_TEXTO_PURO:
        base = f"{n['tipo']} · {n['nome']}{st}{proj}"
        return f"{base}: {caminho}" if caminho else base
    if canal in CANAIS_COM_LINK:
        link = f"arquivo: {caminho}" if caminho else ""
        return f"• {n['tipo']} · {n['nome']}{st} · {link}{proj}  (id={n['id']})"
    # padrão (vscode local ou sem --canal): comportamento de sempre
    return f"• {n['tipo']} · {n['nome']}{st} · {caminho}{proj}  (id={n['id']})"


def busca_grafo(grafo, termo, limite=10, canal=None):
    t = _norm(termo)
    nos_por_id = {n["id"]: n for n in grafo.get("nos", [])}
    achados = []
    for n in grafo.get("nos", []):
        alvo = _norm(f"{n.get('id','')} {n.get('nome','')} {n.get('caminho','')} {n.get('projeto','')} {n.get('resumo','')} {n.get('palavras','')}")
        if t in alvo:
            achados.append(n)
    # Prioriza projetos (dev/prod), vhosts, servicos e estados ativos
    peso_tipo = {"prod": 0, "dev": 1, "vhost": 2, "servico": 3, "banco": 4, "estado": 5, "log": 6, "cron": 7, "sessao": 8}
    achados.sort(key=lambda n: (peso_tipo.get(n["tipo"], 9), n.get("status") not in ("aberto", ""), n["nome"]))
    linhas = []
    for n in achados[:limite]:
        linhas.append(_formata_no(n, canal))
        viz = []
        for ar in sorted(grafo.get("arestas", []), key=lambda x: x["rel"] == "relaciona_auto"):
            if ar["de"] == n["id"] and ar["para"] in nos_por_id:
                v = nos_por_id[ar["para"]]
                viz.append(f"{ar['rel']}→{v['tipo']}:{v['nome']} ({v.get('caminho','')})")
            elif ar["para"] == n["id"] and ar["de"] in nos_por_id:
                v = nos_por_id[ar["de"]]
                viz.append(f"←{ar['rel']}:{v['tipo']}:{v['nome']} ({v.get('caminho','')})")
        if viz:
            marca = "    " if canal in CANAIS_TEXTO_PURO else "    ↳ "
            linhas.append(marca + " | ".join(viz[:5]))
    return linhas, len(achados)


def _trecho_com(arq, t):
    """Primeira linha de arq que contém t (já normalizado), recortada no texto original; None se não há."""
    try:
        linhas = arq.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return None
    for ln in linhas:
        if t in ln.lower() or t in _norm(ln):
            # recorte no texto original: acha por palavra normalizada, sem depender de posição
            ini = max(0, ln.lower().find(t) - 40)
            return ln[ini:ini + 110].strip()
    return None


def citado_em(grafo, termo, excluir_ids=(), limite=8, home=None):
    """ESTADOs que citam o termo no texto (corpo, cabeçalho, `relaciona:`) e não são achado direto.
    Depois dos ESTADOs, se ainda couber, olha o HISTORICO_<SUF>.md ao lado de cada ESTADO_<SUF>.md
    (trecho prefixado por "(histórico) ", nó = o ESTADO dono). Só lê quando alguém busca.
    Lê só os arquivos dos nós tipo estado; devolve ([(nó, trecho)], total). Termo < 3 letras: vazio.
    Para de ler depois de limite+1 citações (total = limite+1 quer dizer 'mais de limite')."""
    t = _norm(termo).strip()
    if len(t) < 3:
        return [], 0
    home = Path(home or Path.home())
    out = []
    estados = []
    for n in grafo.get("nos", []):
        if n.get("tipo") != "estado":
            continue
        cam = n.get("caminho", "")
        arq = home / cam[2:] if cam.startswith("~/") else Path(cam)
        estados.append((n, arq))
        if n["id"] in excluir_ids:
            continue
        tr = _trecho_com(arq, t)
        if tr is not None:
            out.append((n, tr))
        if len(out) > limite:
            break
    if len(out) <= limite:
        for n, arq in estados:
            if not arq.name.startswith("ESTADO_"):
                continue
            tr = _trecho_com(arq.with_name("HISTORICO_" + arq.name[len("ESTADO_"):]), t)
            if tr is not None:
                out.append((n, "(histórico) " + tr))
            if len(out) > limite:
                break
    return out[:limite], len(out)


def _fontes_estado():
    """Arquivos cuja mudança invalida o grafo: todo ESTADO_*.md (via mapa.py) e sessoes.json."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("mapa", Path(__file__).with_name("mapa.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return list(m.achar()) + [Path.home() / "docs/sessoes.json"]


def _grafo_velho(max_horas=24):
    """True se o grafo.json não existe, tem mais de max_horas (mtime) OU algum ESTADO_*.md /
    sessoes.json é mais novo que ele (gatilho por mudança: o cache se refaz sozinho, ~0,1 s)."""
    try:
        gm = GRAFO_JSON.stat().st_mtime
    except OSError:
        return True
    if time.time() - gm > max_horas * 3600:
        return True
    try:
        return any(f.stat().st_mtime > gm for f in _fontes_estado() if f.exists())
    except Exception:
        return False


def cmd_busca(a):
    if _grafo_velho():
        cmd_inventario(a)
    g = json.loads(GRAFO_JSON.read_text(encoding="utf-8"))
    termo = " ".join(a.termo)
    canal = getattr(a, "canal", None)
    linhas, total = busca_grafo(g, termo, limite=10, canal=canal)
    diretos = {n["id"] for n in g.get("nos", []) if len(_norm(termo)) >= 3
               if _norm(termo) in _norm(f"{n.get('id','')} {n.get('nome','')} {n.get('caminho','')} {n.get('projeto','')} {n.get('resumo','')} {n.get('palavras','')}")}
    cit, ncit = citado_em(g, termo, excluir_ids=diretos)
    if not linhas and not cit:
        print(f"nada achado para '{termo}'")
        return
    if linhas:
        print("\n".join(linhas))
        if total > 10:
            print(f"... +{total - 10} resultado(s)")
    if cit:
        print("citado em:")
        for n, tr in cit:
            print(f"• estado · {n['nome']} · {n.get('caminho','')}  «{tr}»")
        if ncit > len(cit):
            print(f"... +{ncit - len(cit)} citação(ões)")


def cmd_vizinhos(a):
    if _grafo_velho():
        cmd_inventario(a)
    g = json.loads(GRAFO_JSON.read_text(encoding="utf-8"))
    nos_por_id = {n["id"]: n for n in g.get("nos", [])}
    nid = a.id
    if nid not in nos_por_id:
        print(f"nó '{nid}' não encontrado")
        return
    n = nos_por_id[nid]
    print(f"{n['tipo']} · {n['nome']} · {n.get('caminho','')} [{n.get('projeto','')}]")
    for ar in sorted(g.get("arestas", []), key=lambda x: x["rel"] == "relaciona_auto"):
        sc = f" {ar['score']:.2f}" if "score" in ar else ""
        if ar["de"] == nid and ar["para"] in nos_por_id:
            v = nos_por_id[ar["para"]]
            print(f"  --({ar['rel']}{sc})--> {v['id']} ({v.get('caminho','')})")
        elif ar["para"] == nid and ar["de"] in nos_por_id:
            v = nos_por_id[ar["de"]]
            print(f"  <--({ar['rel']}{sc})-- {v['id']} ({v.get('caminho','')})")
