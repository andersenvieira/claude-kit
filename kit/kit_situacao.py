#!/usr/bin/env python3
"""Leitor único dos arquivos de situação do kit v3. Todo o kit (comando `kit` e hooks) lê por aqui.

Formato (a identidade vem da pasta e do nome do arquivo, nunca do texto):
  <projeto>/docs/situacao.md            índice do projeto, até 40 linhas
  <projeto>/docs/frentes/<frente>.md    uma frente de trabalho, até 80 linhas
  <projeto>/docs/frentes/arquivo/       frentes concluídas (fora do índice)
  <projeto>/docs/historico.md           uma linha por frente concluída
"""
import re
import unicodedata
from datetime import date
from pathlib import Path

STATUS = ("em andamento", "pausado", "concluido")
CAMPOS_PROJETO = ("projeto", "apelidos", "status", "atualizado", "resumo")
CAMPOS_FRENTE = ("frente", "apelidos", "status", "atualizado", "resumo")
SECOES_PROJETO = ("Frentes", "Documentos", "Decisões gerais")
SECOES_FRENTE = ("Objetivo", "Feito", "Falta", "Decisões", "Em aberto")
LIMITE_PROJETO = 40
LIMITE_FRENTE = 80
# Palavras comuns demais para servir de apelido sozinhas (dariam alarme falso em qualquer pedido).
GENERICAS = {"api", "app", "site", "web", "docs", "doc", "teste", "test", "testes", "backup", "admin", "painel",
             "sistema", "projeto", "dev", "prod", "login", "front", "back", "novo", "nova", "kit", "dados",
             "ponto", "card", "fila", "home", "v2", "central"}
RX_FM = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n", re.S)
# Separador do índice: ": " ou " — " (travessão). Na frente o separador é opcional; no documento é obrigatório.
RX_ITEM_FRENTE = re.compile(r"^-\s+([a-z0-9][a-z0-9-]*)\s+\(([^)]+)\)\s*(?::|[—–])?\s*(.*)$")
RX_ITEM_DOC = re.compile(r"^-\s+`?([^`:\s]+\.[A-Za-z0-9]+)`?(?:\s*:|\s+[—–])\s*(.+)$")
FORMATO_FRENTE = "- nome (status): resumo   (ou  - nome (status) — resumo)"
FORMATO_DOC = "- caminho.md: para que serve   (ou  - caminho.md — para que serve)"


def norm(s):
    """minúsculo, sem acento: 'Situação' -> 'situacao'."""
    s = unicodedata.normalize("NFD", str(s or "").lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def resumo_modelo(resumo):
    """True se o resumo ainda é o texto-modelo '(1 linha: ...)' que `kit iniciar` e `kit frente` deixam."""
    return str(resumo or "").lstrip().startswith("(1 linha")


def apelido_invalido(palavra):
    """Motivo (texto curto) de a palavra não servir de apelido, ou None se serve. Só a palavra inteira comum
    é recusada: 'central do bairro' vale, 'central' sozinha não."""
    p = " ".join(str(palavra or "").split())
    if not p:
        return "apelido vazio"
    if "," in p or any(ord(c) < 32 for c in str(palavra)):
        return "apelido sem vírgula nem quebra de linha"
    if len(p) > 40:
        return "apelido com mais de 40 caracteres"
    if len(re.sub(r"[^a-z0-9]", "", norm(p))) < 3:
        return f"apelido '{p}' curto demais (mínimo 3 letras)"
    if norm(p) in GENERICAS:
        return f"apelido '{p}' comum demais (daria alarme falso)"
    return None


def lista(valor):
    return [x.strip() for x in (valor or "").split(",") if x.strip()]


def ler(caminho):
    """Lê um arquivo de situação. Devolve dict com: caminho, campos, secoes {nome: (ini, fim)} em linhas
    1-based (só o conteúdo, sem o título), linhas (total), ordem_campos. Arquivo ausente: None."""
    p = Path(caminho)
    try:
        texto = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    linhas = texto.splitlines()
    campos, ordem = {}, []
    inicio_corpo = 0
    m = RX_FM.match(texto if texto.endswith("\n") else texto + "\n")
    if m:
        for ln in m.group(1).splitlines():
            if ":" in ln:
                k, v = ln.split(":", 1)
                if k.strip() not in campos:  # campo repetido: vale o primeiro, o mesmo onde `kit apelido` grava
                    campos[k.strip()] = v.strip()
                    ordem.append(k.strip())
        inicio_corpo = m.group(0).count("\n")
    # Título repetido: vale a primeira seção, a mesma onde `kit` grava (a repetida fica de fora).
    secoes, atual, ini = {}, None, 0
    for i in range(inicio_corpo, len(linhas)):
        if linhas[i].startswith("## "):
            if atual:
                secoes.setdefault(atual, (ini, i))
            atual, ini = linhas[i][3:].strip(), i + 2
    if atual:
        secoes.setdefault(atual, (ini, len(linhas)))
    # tira linhas vazias do fim de cada seção
    for nome, (a, b) in list(secoes.items()):
        while b >= a and b > 0 and not linhas[b - 1].strip():
            b -= 1
        secoes[nome] = (a, b)
    return {"caminho": p, "campos": campos, "ordem_campos": ordem, "secoes": secoes,
            "linhas": len(linhas), "texto": linhas, "corpo_ini": inicio_corpo}


def secao(info, nome):
    """(ini, fim) da seção pelo nome, sem ligar para acento e caixa. None se não houver ou estiver vazia."""
    for k, v in info["secoes"].items():
        if norm(k) == norm(nome):
            return v if v[1] >= v[0] else None
    return None


def linhas_da_secao(info, nome):
    faixa = secao(info, nome)
    if not faixa:
        return []
    return [l for l in info["texto"][faixa[0] - 1:faixa[1]] if l.strip()]


def frentes_do_indice(info):
    """[(nome, status, resumo), ...] da seção '## Frentes' do índice."""
    out = []
    for l in linhas_da_secao(info, "Frentes"):
        m = RX_ITEM_FRENTE.match(l.strip())
        if m:
            out.append((m.group(1), norm(m.group(2)).strip(), m.group(3).strip()))
    return out


def linhas_fora_do_formato(info):
    """[(seção, linha, formato esperado)] das linhas de ## Frentes e ## Documentos que COMEÇAM com '- ' (sem recuo) e que
    o leitor não entende. Texto livre e subitem recuado ('  - detalhe') não contam: seriam alarme falso."""
    out = []
    for nome, rx, formato in (("Frentes", RX_ITEM_FRENTE, FORMATO_FRENTE), ("Documentos", RX_ITEM_DOC, FORMATO_DOC)):
        for l in linhas_da_secao(info, nome):
            if l.startswith("- ") and not rx.match(l.strip()):
                out.append((nome, l.strip(), formato))
    return out


def documentos_do_indice(info):
    """[(caminho relativo à pasta do projeto, para que serve), ...] da seção '## Documentos'."""
    out = []
    for l in linhas_da_secao(info, "Documentos"):
        m = RX_ITEM_DOC.match(l.strip())
        if m:
            out.append((m.group(1), m.group(2).strip()))
    return out


def validar(info, tipo, nome_esperado):
    """Lista de problemas (texto curto). tipo: 'projeto' (docs/situacao.md) ou 'frente' (docs/frentes/x.md).
    nome_esperado: nome da pasta do projeto ou do arquivo da frente (a identidade)."""
    if info is None:
        return ["arquivo não existe"]
    campos_ok = CAMPOS_PROJETO if tipo == "projeto" else CAMPOS_FRENTE
    secoes_ok = SECOES_PROJETO if tipo == "projeto" else SECOES_FRENTE
    limite = LIMITE_PROJETO if tipo == "projeto" else LIMITE_FRENTE
    c = info["campos"]
    probs = []
    if not info["ordem_campos"]:
        probs.append("sem cabeçalho (--- ... ---)")
    for k in campos_ok:
        if k not in c:
            probs.append(f"falta o campo {k}:")
    for k in info["ordem_campos"]:
        if k not in campos_ok:
            probs.append(f"campo desconhecido {k}: (use só {', '.join(campos_ok)})")
    chave = "projeto" if tipo == "projeto" else "frente"
    if c.get(chave) and c[chave] != nome_esperado:
        probs.append(f"{chave}: '{c[chave]}' diferente do nome da {'pasta' if tipo == 'projeto' else 'arquivo'} "
                     f"'{nome_esperado}' (vale o nome da {'pasta' if tipo == 'projeto' else 'arquivo'})")
    if "status" in c and norm(c["status"]) not in STATUS:
        probs.append(f"status '{c['status']}' inválido (use: {', '.join(STATUS)})")
    if "atualizado" in c:
        try:
            date.fromisoformat(c["atualizado"])
        except ValueError:
            probs.append(f"atualizado '{c['atualizado']}' não é data AAAA-MM-DD")
    if "resumo" in c and len(c["resumo"]) > 160:
        probs.append("resumo passa de 160 caracteres")
    for a in lista(c.get("apelidos")):
        if len(norm(a)) < 3:
            probs.append(f"apelido '{a}' curto demais")
        elif norm(a) in GENERICAS:
            probs.append(f"apelido '{a}' comum demais (daria alarme falso)")
    for s in secoes_ok:
        if not any(norm(k) == norm(s) for k in info["secoes"]):
            probs.append(f"falta a seção ## {s}")
    if info["linhas"] > limite:
        probs.append(f"{info['linhas']} linhas (limite {limite}): mova o resolvido para docs/historico.md")
    return probs
