#!/usr/bin/env python3
"""Drill semanal da máquina: perguntas às cegas, gabarito ao vivo, erros viram lições. Só stdlib.

  drill.py --gerar                 sorteia 5 perguntas, grava o gabarito ao vivo em <docs_dir>/drill/
  drill.py --corrigir RESP.json    compara respostas ({id: valor}) com o gabarito; erros viram lições
  drill.py --replay AAAA-MM-DD     gabarito a partir do backup daquele dia (só leitura); exige "drill_replay" no config

Pasta e origem vêm de ~/.config/cerebro/config.json (padrão de cerebro_config.py):
  docs_dir      pasta do cérebro; o drill grava em <docs_dir>/drill/ e as lições em <docs_dir>/LICOES.md
  drill_banco   [[id, pergunta, "num"|"txt", comando], ...] perguntas extras da sua máquina
  drill_replay  {"remote": "nome:", "pasta": "Backups", "chave": "/caminho/da/chave", "cron": ["usuario", ...]}
                remote = remote do rclone; layout esperado em <pasta>/<data>/system/: packages/dpkg-selections.txt,
                packages/enabled-services.txt, cron/crontabs/<usuario>.gpg, etc/etc.tar.gz.gpg.
                Sem "drill_replay" o --replay sai com "Não verificado" e não toca em rclone.
Item .gpg só é lido se a chave estiver legível por este usuário; senão vira "Não verificado". A chave nunca é impressa.
"""
import argparse, datetime, json, os, random, re, shutil, subprocess, sys, tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cerebro_config import config

NV = "Não verificado"

# id, pergunta, tipo (num = tolerância ±10%; txt = igualdade sem caixa), comando que dá o gabarito
BANCO = [
    ("ram_disponivel_mb", "Quanta RAM disponível (MB) a máquina tem agora?", "num",
     "free -m | awk '/^Mem:/{print $7}'"),
    ("disco_pct", "Quantos % do disco / estão usados?", "num",
     "df --output=pcent / | tail -1 | tr -dc 0-9"),
    ("nginx", "O nginx está ativo? (active/inactive)", "txt", "systemctl is-active nginx"),
    ("cron", "O serviço de cron está ativo? (active/inactive)", "txt",
     "systemctl is-active cron || systemctl is-active crond"),
    ("timers", "Quantos timers systemd existem (list-timers --all)?", "num",
     "systemctl list-timers --all --no-legend --no-pager | grep -c '\\.timer'"),
    ("crontab_linhas", "Quantas linhas ativas (sem comentário/vazias) tem o seu crontab?", "num",
     "crontab -l | grep -vcE '^[[:space:]]*(#|$)'"),
    ("uptime_dias", "Há quantos dias (inteiros) a máquina está ligada?", "num",
     "awk '{print int($1/86400)}' /proc/uptime"),
    ("fuso", "Qual o fuso horário do sistema?", "txt", "timedatectl show -p Timezone --value"),
    ("kernel", "Qual a versão do kernel (uname -r)?", "txt", "uname -r"),
]


def banco():
    """Perguntas do kit + as extras do config (drill_banco). Entrada malformada é ignorada."""
    extras = [tuple(q) for q in (config().get("drill_banco") or [])
              if isinstance(q, (list, tuple)) and len(q) == 4 and q[2] in ("num", "txt")]
    return list(BANCO) + extras


def docs():
    return Path(config()["docs_dir"]).expanduser()


def pasta_drill():
    return str(docs() / "drill")


def arq_licoes():
    return str(docs() / "LICOES.md")


def sh(cmd, timeout=60):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout,
                           env={**os.environ, "LC_ALL": "C"})
    except subprocess.TimeoutExpired:
        return ""
    return r.stdout.strip()


def hoje():
    return datetime.date.today().isoformat()


def grava(path, texto):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(texto)


# ---------------------------------------------------------------- gerar
def gerar():
    # pergunta sem gabarito (comando falhou/serviço ausente) não entra: corrigiria contra "" e geraria lição falsa
    pool = [(q, sh(q[3])) for q in banco()]
    pool = [(q, g) for q, g in pool if g]
    if not pool:
        sys.exit(f"{NV}: nenhum comando do banco devolveu gabarito nesta máquina")
    itens = []
    for (qid, perg, tipo, cmd), gab in random.sample(pool, min(5, len(pool))):
        itens.append({"id": qid, "pergunta": perg, "tipo": tipo, "comando": cmd, "gabarito": gab})
    d, pasta = hoje(), pasta_drill()
    grava(os.path.join(pasta, f"drill-{d}.json"),
          json.dumps({"data": d, "itens": itens}, ensure_ascii=False, indent=2) + "\n")
    md = [f"# Drill {d} — responda sem olhar", "",
          'Respostas em JSON {"id": valor} e rode: drill.py --corrigir arquivo.json', ""]
    for i, it in enumerate(itens, 1):
        md.append(f"{i}. `{it['id']}` — {it['pergunta']}")
    grava(os.path.join(pasta, f"drill-{d}-perguntas.md"), "\n".join(md) + "\n")
    print(f"drill {d}: {len(itens)} perguntas em {pasta}/drill-{d}-perguntas.md")


# ---------------------------------------------------------------- corrigir
def confere(tipo, esperado, dado):
    dado = str(dado).strip()
    if tipo == "num":
        try:
            e, r = float(esperado), float(dado.replace(",", "."))
        except ValueError:
            return False
        return abs(r - e) <= 0.10 * abs(e) if e else r == 0
    return dado.lower() == str(esperado).strip().lower()


def corrigir(arq):
    with open(arq, encoding="utf-8") as f:
        resp = json.load(f)
    pasta, licoes = pasta_drill(), arq_licoes()
    alvo = resp.pop("_drill", None)
    if alvo is None:
        achados = sorted(x for x in os.listdir(pasta) if re.fullmatch(r"drill-\d{4}-\d\d-\d\d\.json", x)) \
            if os.path.isdir(pasta) else []
        if not achados:
            sys.exit("sem drill-DATA.json; rode --gerar")
        alvo_arq = os.path.join(pasta, achados[-1])
    else:
        if not re.fullmatch(r"\d{4}-\d\d-\d\d", str(alvo)):
            sys.exit("_drill deve ser AAAA-MM-DD")
        alvo_arq = os.path.join(pasta, f"drill-{alvo}.json")
    with open(alvo_arq, encoding="utf-8") as f:
        gab = json.load(f)
    data_br = datetime.date.today().strftime("%d/%m")
    existentes = Path(licoes).read_text(encoding="utf-8") if os.path.exists(licoes) else ""
    acertos, novas = 0, []
    for it in gab["itens"]:
        dado = resp.get(it["id"])
        if dado is not None and confere(it["tipo"], it["gabarito"], dado):
            acertos += 1
            print(f"OK    {it['id']}: {dado}")
        else:
            print(f"ERRO  {it['id']}: respondi {dado!r}, era {it['gabarito']!r}")
            novas.append(f"- {data_br} · {it['pergunta']} · errei {dado if dado is not None else '(sem resposta)'}, "
                         f"era {it['gabarito']} · {it['comando']}")
    print(f"{acertos}/{len(gab['itens'])} acertos ({gab['data']})")
    novas = [n for n in novas if n not in existentes]
    if novas:
        os.makedirs(os.path.dirname(licoes), exist_ok=True)
        with open(licoes, "a", encoding="utf-8") as f:
            if existentes and not existentes.endswith("\n"):
                f.write("\n")
            f.write("\n".join(novas) + "\n")
        print(f"{len(novas)} lição(ões) anexada(s) em {licoes}:")
        print("\n".join(novas))


# ---------------------------------------------------------------- replay
def gpg_stdout(arq, chave):
    """Decifra para bytes em memória; a chave só vai como --passphrase-file (nunca lida aqui)."""
    r = subprocess.run(["gpg", "--batch", "--quiet", "--pinentry-mode", "loopback",
                        "--passphrase-file", chave, "-d", arq], capture_output=True)
    return r.stdout if r.returncode == 0 else None


def origem_replay():
    """drill_replay do config (ou None). Sem ela não há de onde ler: o replay não adivinha remote nem pasta."""
    o = config().get("drill_replay")
    if not isinstance(o, dict) or not o.get("remote") or not o.get("pasta"):
        return None
    return o


def replay(data):
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", data):
        sys.exit("data deve ser AAAA-MM-DD")
    o = origem_replay()
    if o is None:
        sys.exit(f"{NV}: sem 'drill_replay' (remote e pasta) em {os.environ.get('CEREBRO_CONFIG') or '~/.config/cerebro/config.json'}")
    chave = os.path.expanduser(o.get("chave") or "")
    usuarios = [u for u in (o.get("cron") or []) if re.fullmatch(r"[\w.-]+", str(u))]
    base = f"{o['remote']}{o['pasta'].strip('/')}/{data}"
    ls = subprocess.run(["rclone", "lsf", base + "/", "--max-depth", "1"], capture_output=True, text=True)
    if ls.returncode != 0 or not ls.stdout.strip():
        sys.exit(f"sem backup em {base}")
    tmp = tempfile.mkdtemp(prefix=f"replay-{data}-")
    os.chmod(tmp, 0o700)
    itens = []
    pode_decifrar = bool(chave) and os.access(chave, os.R_OK)
    motivo_gpg = "" if pode_decifrar else f"chave de decifrar ({chave or 'não configurada'}) não legível por este usuário"

    def item(id_, perg, resp, comando, motivo=""):
        d = dict(id=id_, pergunta=perg, resposta=resp, tipo="num", comando=comando,
                 status="verificado" if resp is not None else NV)
        if resp is None:
            d["motivo"] = motivo
        itens.append(d)

    def baixa(rel):
        dest = os.path.join(tmp, rel.replace("/", "_"))
        r = subprocess.run(["rclone", "copyto", f"{base}/{rel}", dest], capture_output=True)
        return dest if r.returncode == 0 and os.path.exists(dest) else None

    try:
        r = subprocess.run(["rclone", "size", "--json", base], capture_output=True, text=True, timeout=300)
        try:
            tam = json.loads(r.stdout)["bytes"]
        except (ValueError, KeyError):
            tam = None
        item("backup_bytes", "Tamanho total do backup do dia (bytes)?", tam, f"rclone size {base}", "rclone size falhou")

        p = baixa("system/packages/dpkg-selections.txt")
        n = sum(1 for l in Path(p).read_text().splitlines() if l.split()[-1:] == ["install"]) if p else None
        item("pacotes_instalados", "Quantos pacotes dpkg instalados?", n,
             "dpkg --get-selections | grep -c 'install$'", "dpkg-selections.txt ausente no backup")

        p = baixa("system/packages/enabled-services.txt")
        en = [l.split()[0] for l in Path(p).read_text().splitlines() if len(l.split()) >= 2 and l.split()[1] == "enabled"] if p else None
        for sufixo, perg in ((".service", "Quantos .service habilitados?"), (".timer", "Quantos .timer habilitados?")):
            item(f"{sufixo[1:]}s_habilitados", perg,
                 None if en is None else sum(u.endswith(sufixo) for u in en),
                 f"systemctl list-unit-files --state=enabled | grep -c '\\{sufixo}'", "enabled-services.txt ausente no backup")

        total = None
        if pode_decifrar and usuarios:
            total = 0
            for u in usuarios:
                arq = baixa(f"system/cron/crontabs/{u}.gpg")
                dados = gpg_stdout(arq, chave) if arq else None
                if dados is None:
                    total = None
                    break
                total += sum(1 for l in dados.decode("utf-8", "replace").splitlines()
                             if l.strip() and not l.strip().startswith("#"))
        item("crontab_linhas", "Quantas linhas ativas de crontab (usuários de drill_replay.cron)?", total,
             "crontab -l | grep -vcE '^[[:space:]]*(#|$)'",
             motivo_gpg or ("drill_replay.cron vazio" if not usuarios else "falha ao decifrar"))

        nconf = None
        if pode_decifrar:
            arq = baixa("system/etc/etc.tar.gz.gpg")
            dados = gpg_stdout(arq, chave) if arq else None
            if dados is not None:
                lst = subprocess.run(["tar", "-tz"], input=dados, capture_output=True).stdout.decode("utf-8", "replace")
                nconf = len(re.findall(r"(?m)^(?:\./)?etc/nginx/(?:conf\.d|sites-enabled)/[^/]+\.conf$", lst))
        item("nginx_confs", "Quantos arquivos *.conf em /etc/nginx/conf.d (ou sites-enabled)?", nconf,
             "ls /etc/nginx/conf.d/*.conf | wc -l", motivo_gpg or "falha ao decifrar")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    saida = os.path.join(pasta_drill(), f"replay-{data}.json")
    grava(saida, json.dumps({"data": data, "gerado": hoje(), "base": base, "itens": itens},
                            ensure_ascii=False, indent=2) + "\n")
    for it in itens:
        print(f"{it['id']}: {it['resposta'] if it['status'] == 'verificado' else NV}")
    print(f"-> {saida} (pasta temporária removida: {not os.path.exists(tmp)})")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--gerar", action="store_true")
    g.add_argument("--corrigir", metavar="ARQ_RESPOSTAS.json")
    g.add_argument("--replay", metavar="AAAA-MM-DD")
    a = ap.parse_args()
    if a.gerar:
        gerar()
    elif a.corrigir:
        corrigir(a.corrigir)
    else:
        replay(a.replay)


if __name__ == "__main__":
    main()
