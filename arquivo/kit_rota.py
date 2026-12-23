#!/usr/bin/env python3
"""Roteiro local: LOCAL + TIPO + MODO do pedido, por script, a custo zero de modelo.
SÓ SUGERE: devolve até 2 linhas de texto fixo para o hook projeto-citado injetar. Nunca bloqueia, nunca repete
o texto do pedido (as linhas vêm da tabela abaixo) e a urgência nunca é deduzida.
Pergunta antes de agir só em dois casos: palavra realmente destrutiva (apagar, deletar, excluir, truncar, drop, wipe,
reset --hard, rm -rf, migrate:fresh) ou pedido sem objeto claro depois do verbo. Verbo + objeto claros (ex.: "tira o
redirecionamento do chat") seguem a rota normal, com lembrete de backup quando o verbo é de remoção.
Os radicais são palpite inicial (desenho 15/12/2026, parte B): ajustar com o contador (kit_contador.py)."""
import re
import unicodedata
from pathlib import Path

JANELA = 14          # só as primeiras palavras do pedido contam (o verbo vem no começo)
MAX_PEDIDO = 1500    # acima disso é texto colado, não pedido
MAX_LINHAS = 2


def norm(s):
    s = unicodedata.normalize("NFD", str(s or "").lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def _rx(*padroes):
    """Casa só no começo de palavra: 'zer' não pega 'fazer' nem 'dizer'."""
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(padroes) + ")")


# Tabela (tipo, palavra-chave, regex). A palavra-chave é FIXA, escrita aqui: é ela que o contador grava, nunca o
# que o usuário digitou. Vale a palavra que aparece primeiro; destrutivo ganha de qualquer outro tipo.
ENTRADAS = [
    ("destrutivo", "remov", r"remov\w*"), ("destrutivo", "remoc", r"remoc\w*"), ("destrutivo", "retir", r"retir\w*"),
    ("destrutivo", "tir", r"tir(?:a|ar|e|em|ei)\b"), ("destrutivo", "apag", r"apag\w*"),
    ("destrutivo", "exclu", r"exclu(?:i|ir|a|e|am|o)\b"), ("destrutivo", "exclusao", r"exclusao\b"),
    ("destrutivo", "delet", r"delet\w*"), ("destrutivo", "limp", r"limp(?:a|ar|e|em|eza)\b"),
    ("destrutivo", "zer", r"zer(?:a|ar|e|em|ei)\b"), ("destrutivo", "renov", r"renov\w*"),
    ("destrutivo", "reset", r"reset\w*"), ("destrutivo", "reinici", r"reinici\w*"),
    ("destrutivo", "substitu", r"substitu\w*"), ("destrutivo", "sobrescrev", r"sobrescrev\w*"),
    ("destrutivo", "desativ", r"desativ\w*"), ("destrutivo", "deslig", r"deslig\w*"),
    ("destrutivo", "cancel", r"cancel\w*"), ("destrutivo", "arquiv", r"arquiv(?:a|ar|e|em|ei)\b"),
    ("destrutivo", "revert", r"revert\w*"), ("destrutivo", "derrub", r"derrub\w*"),
    ("destrutivo", "drop", r"drop\b"), ("destrutivo", "truncate", r"truncate\b"), ("destrutivo", "wipe", r"wipe\b"),
    ("destrutivo", "trunc", r"trunc(?:a|ar|e|em|ei)\b"), ("destrutivo", "migrate:fresh", r"migrate:(?:fresh|refresh)\b"),
    ("destrutivo", "rm -rf", r"rm -rf\b"),
    ("planejar", "planej", r"planej\w*"), ("planejar", "plano", r"plano\b"), ("planejar", "ideia", r"ideia\w*"),
    ("planejar", "como ficaria", r"como ficaria"), ("planejar", "pensar", r"pensar\b"),
    ("planejar", "brainstorm", r"brainstorm\w*"), ("planejar", "propost", r"propost\w*"),
    ("requisitos", "questiona", r"questiona\w*"), ("requisitos", "pressiona", r"pressiona\w*"),
    ("requisitos", "requisit", r"requisit\w*"),
    ("alterar", "mud", r"mud(?:a|ar|e|em|ei|anca|ancas)\b"),
    ("alterar", "alter", r"alter(?:a|ar|e|em|ei|acao|acoes)\b"), ("alterar", "ajust", r"ajust\w*"),
    ("alterar", "troc", r"troc(?:a|ar|e|em|ei)\b"), ("alterar", "coloc", r"coloc(?:a|ar|e|em)\b"),
    ("alterar", "acrescent", r"acrescent\w*"), ("alterar", "melhor", r"melhor(?:a|ar|e|em)\b"),
    ("alterar", "adicion", r"adicion\w*"),
    ("corrigir", "corrig", r"corrig\w*"), ("corrigir", "correc", r"correc\w*"), ("corrigir", "consert", r"consert\w*"),
    ("corrigir", "bug", r"bugs?\b"), ("corrigir", "erro", r"erros?\b"), ("corrigir", "quebr", r"quebr\w*"),
    ("corrigir", "nao funciona", r"nao funciona"),
    ("revisar", "revis", r"revis\w*"), ("revisar", "confer", r"confer\w*"), ("revisar", "review", r"review\b"),
    ("revisar", "olhar", r"olhar\b"),
    ("status", "como esta", r"como esta\b"), ("status", "situac", r"situac\w*"), ("status", "status", r"status\b"),
    ("status", "onde parou", r"onde parou"), ("status", "onde paramos", r"onde paramos"),
    ("publicar", "public", r"public(?:a|ar|e|em|acao)\b"), ("publicar", "sobe", r"sobe\b"),
    ("publicar", "subir", r"subir\b"), ("publicar", "deploy", r"deploy\w*"), ("publicar", "no ar", r"no ar\b"),
    ("investigar", "investig", r"investig\w*"), ("investigar", "descobr", r"descobr\w*"),
    ("investigar", "por que", r"por que\b"), ("investigar", "causa", r"causa\b"),
    ("investigar", "analis", r"analis(?:a|ar|e|em)\b"), ("investigar", "pesquis", r"pesquis\w*"),
    ("investigar", "o que aconteceu", r"o que aconteceu"),
]
ENTRADAS = [(t, k, _rx(r)) for t, k, r in ENTRADAS]
PALAVRAS = {k: t for t, k, _ in ENTRADAS}   # palavra-chave -> tipo (lista branca do contador)
TIPOS_VALIDOS = {t for t, _, _ in ENTRADAS}
MUTAVEIS = {"alterar", "corrigir", "publicar"}   # sem local e pedido curto = dúbio

SUGESTAO = {
    "planejar": "skill planejamento (pergunte, proponha, pare no ok do dono)",
    "requisitos": "skill requisitos",
    "alterar": "skill desenvolvimento (padrão de mudança, 6 passos)",
    "corrigir": "skill depuracao se a causa não é conhecida; senão desenvolvimento",
    "revisar": "agente qa (revisor-seg se tocar segurança)",
    "status": "script `kit onde <projeto>`, sem modelo",
    "publicar": "agente devops (resumo e o ok do dono antes)",
    "investigar": "só leitura, skill depuracao ou incidente; não altere nada",
}
MODO_PLANEJAMENTO = _rx(r"como ficaria", r"ideia\w*", r"pensar\b", r"plano\b", r"planej\w*", r"brainstorm\w*",
                        r"propost\w*")
VAGOS = {"isso", "aquilo", "tudo", "coisa", "negocio", "troco"}
# Palavra realmente destrutiva (vale na janela inteira): com ela a rota manda perguntar o alvo e o backup.
FORTES = _rx(r"apag\w*", r"delet\w*", r"exclu(?:i|ir|a|e|am|o)\b", r"exclusao\b", r"trunc\w*", r"drop\b", r"wipe\b",
             r"reset\s+--hard", r"rm\s+-rf", r"migrate:(?:fresh|refresh)", r"db:wipe")
# Depois do verbo: artigos e preposições são pulados; a primeira palavra que sobra é o objeto, e se for uma referência
# solta ("isso", "ali", "agora") não há objeto claro.
ARTIGOS = {"o", "a", "os", "as", "um", "uma", "uns", "umas", "de", "do", "da", "dos", "das", "no", "na", "nos", "nas",
           "em", "pra", "para", "por", "pelo", "pela", "ao", "aos", "e", "ate", "com", "que", "se", "me"}
SOLTAS = VAGOS | {"ja", "so", "tambem", "agora", "ai", "dai", "la", "ali", "aqui", "esse", "essa", "esses", "essas",
                  "este", "esta", "aquele", "aquela", "mais", "pouco"}
LOCAL_KIT = _rx(r"kit\b", r"hooks?\b", r"skills?\b", r"agentes?\b", r"claude\.md", r"settings\b")
LOCAL_SERVIDOR = _rx(r"vps\b", r"nginx\b", r"servidor\w*", r"firewall\b", r"crontab\b", r"ssh\b")

# fala leiga -> termo certo (glossário). Só aparece em pedido com ação reconhecida.
TERMOS_LEIGOS = {
    "rollback": _rx(r"volta(?:r)? (?:a )?versao anterior", r"desfaz\w* (?:a )?publicacao", r"voltar atras"),
    "hotfix": _rx(r"correcao urgente", r"conserto urgente"),
    "backup": _rx(r"copia de seguranca"),
    "staging": _rx(r"ambiente de teste", r"copia de teste", r"versao de teste"),
    "changelog": _rx(r"lista de novidades", r"o que mudou na versao"),
    "backlog": _rx(r"lista de pedidos"),
    "feature flag": _rx(r"liga(?:r)? e desliga(?:r)?"),
    "commit": _rx(r"salvar (?:a|as) mudanca"),
    "pull request": _rx(r"juntar (?:a )?mudanca", r"juntar o ramo"),
    "MVP": _rx(r"produto minimo"),
    "multi-tenant": _rx(r"varios clientes no mesmo sistema"),
}
SOCORRO = re.compile(r"(?<![A-Za-z0-9])SOCORRO(?![A-Za-z0-9])")  # só maiúsculas, palavra inteira
VAZIO = {"linhas": [], "tipo": None, "palavra": None}


def ignorar(texto):
    """Notificação de agente, comando '/', texto colado: o roteiro e o contador ficam calados."""
    t = (texto or "").strip()
    if not t or t.startswith("/") or t.startswith("<") or len(t) > MAX_PEDIDO:
        return True
    c = t.casefold()
    return c.startswith("another claude session") or "<task-notification" in c or "[subagent hand-back]" in c


def _primeiro(tipos_destrutivo, janela):
    achado = None
    for tipo, chave, rx in ENTRADAS:
        if (tipo == "destrutivo") != tipos_destrutivo:
            continue
        m = rx.search(janela)
        if m and (achado is None or m.start() < achado[0]):
            achado = (m.start(), tipo, chave, m.end())
    return achado


def _acao(janela):
    """(tipo, palavra-chave da tabela, fim da palavra): destrutivo vale sobre os outros; senão o que vem primeiro."""
    a = _primeiro(True, janela) or _primeiro(False, janela)
    return (a[1], a[2], a[3]) if a else (None, None, 0)


def urgencia_instalada():
    return (Path.home() / ".claude/skills/kit-urgencia/SKILL.md").is_file()


def rota(texto, locais=(), urgencia=None):
    """{'linhas': [até 2 linhas '[rota] ...'], 'tipo': tipo reconhecido ou None}.
    locais: nomes dos projetos já citados no pedido (vêm do kit_projetos, não do texto)."""
    if ignorar(texto):
        return dict(VAZIO)
    t = norm(texto)
    palavras = t.split()
    janela = " ".join(palavras[:JANELA])
    tipo, palavra, fim = _acao(janela)
    linhas = []
    if tipo:
        rotulo = " + ".join(list(locais)[:3]) or ("kit" if LOCAL_KIT.search(t) else
                                                  "servidor" if LOCAL_SERVIDOR.search(t) else "")
        depois = re.findall(r"[a-z0-9]+", janela[fim:])[:4]
        vago = bool(VAGOS & set(depois[:3]))
        objeto = next((w for w in depois if w not in ARTIGOS), None)
        claro = bool(rotulo) or (objeto is not None and objeto not in SOLTAS)
        if tipo == "destrutivo" and (FORTES.search(janela) or not claro or vago):
            linhas.append(f"[rota] {rotulo or 'local não citado'} · destrutivo"
                          + (" · alvo vago" if vago else "")
                          + " → pergunte o que exatamente será feito (alvo e lugar) e confirme o backup antes de agir;"
                            " não aja ainda")
        elif tipo == "destrutivo":
            linhas.append(f"[rota] {rotulo or 'local não citado'} · remoção ou troca · execução → skill desenvolvimento"
                          " (padrão de mudança); backup antes se tocar dado, arquivo ou servidor")
        elif vago or (tipo in MUTAVEIS and not claro):
            motivo = "alvo vago" if vago else "falta o objeto"
            linhas.append(f"[rota] dúbio ({motivo}) → pergunte o que exatamente você quer, onde e com que resultado,"
                          " antes de agir")
        else:
            modo = "planejamento" if tipo in ("planejar", "requisitos") or MODO_PLANEJAMENTO.search(janela) \
                else "execução"
            l = f"[rota] {rotulo or 'local não citado'} · {tipo} · {modo} → {SUGESTAO[tipo]}"
            for termo, rx in TERMOS_LEIGOS.items():
                if rx.search(t):
                    l += f" · termo: {termo}"
                    break
            linhas.append(l)
    if SOCORRO.search(texto) and (urgencia_instalada() if urgencia is None else urgencia):
        linhas.append("[rota] urgência não liga sozinha: se for urgência, digite /kit-urgencia <pedido> "
                      "(backup, 1 linha e a sua confirmação antes de agir)")
    return {"linhas": linhas[:MAX_LINHAS], "tipo": tipo, "palavra": palavra}
