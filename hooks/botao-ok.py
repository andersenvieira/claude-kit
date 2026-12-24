#!/usr/bin/env python3
"""Botão registra: o ok dado na tela (AskUserQuestion) vira uma linha em docs/aprovacoes.md do projeto.

PreToolUse: NEGA a pergunta que já chega com resposta preenchida pelo agente; na chamada limpa do agente principal,
anota as perguntas. PostToolUse: grava só se a chamada foi anotada, se não é de subagente e se a pergunta tem o
cabeçalho "Ok: <ação>", escolha única, só as opções "Aprovar" (sem prévia) e "Não aprovar" e a resposta é "Aprovar".
Linha: `data | ação | [projeto] pergunta (Aprovar: descrição) | "ok <dono>" | botão` (<dono>: chave "dono" do config
do kit). O projeto vai na linha, e não é exigido na pergunta, porque ação de servidor ("Reiniciar o nginx?") não cita pasta.
Fora de um projeto (trabalho da máquina, conversa aberta na home), a linha vai para ~/docs/aprovacoes.md, se
~/docs existir, com `[máquina: <pasta>]`; o devops não aceita essa marca para publicar projeto.
Qualquer dúvida = não grava. Não é barreira contra quem controla o shell ou o programa que mostra a pergunta."""
import datetime
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path

APROVAR = "Aprovar"
NEGAR = "Não aprovar"
MARCA = "Ok:"
DA_TELA = ("answers", "annotations", "response", "followUp", "afkTimeoutMs")  # quem preenche é a tela, nunca o agente
_BIDI = re.compile("[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")  # mostra na tela um texto diferente do que é gravado
_ID = re.compile(r"[\w-]{1,120}")
VALIDADE_S = 86400
# O que a tela manda (doc oficial do AskUserQuestion; conferido no clique real de 24/12): qualquer outro campo é recusado.
CAMPOS_DA_PERGUNTA = frozenset(("question", "header", "options", "multiSelect"))
CAMPOS_DA_OPCAO = frozenset(("label", "description"))  # "preview" fica de fora: não vai para a linha e muda o que o dono vê
LIMITE_CABECALHO = 12  # a tela corta o cabeçalho em 12 caracteres, contando o "Ok: "
CAMPOS_DO_TOPO = frozenset(("questions", "metadata", "answers", "annotations"))  # answers/annotations: tratados à parte
AJUSTE = (f"Ajuste: cabeçalho `Ok: <ação>` com até {LIMITE_CABECALHO} caracteres (contando o `Ok: `), escolha única, só as "
          f"opções `{APROVAR}` e `{NEGAR}` (rótulo e descrição, sem prévia), nenhum campo extra, e pergunte de novo.")


def limpar(texto):
    """Uma linha, sem caractere de controle e sem "|" (não cria linha nem coluna)."""
    texto = "".join(" " if unicodedata.category(c).startswith("C") else c for c in texto)
    return " ".join(texto.replace("|", "/").split())


def perguntas(dados):
    ti = dados.get("tool_input")
    ps = ti.get("questions") if isinstance(ti, dict) else None
    return [p for p in ps if isinstance(p, dict)] if isinstance(ps, list) else []


def marcada(p):
    return isinstance(p.get("header"), str) and p["header"].startswith(MARCA)


def rotulos(p):
    opcoes = p.get("options")
    return [o.get("label") for o in opcoes if isinstance(o, dict)] if isinstance(opcoes, list) else []


def textos(valor):
    """Todo texto dentro de um valor do JSON (chaves e valores, em qualquer nível)."""
    pilha = [valor]
    while pilha:
        v = pilha.pop()
        if isinstance(v, str):
            yield v
        elif isinstance(v, dict):
            pilha += [*v, *v.values()]
        elif isinstance(v, list):
            pilha += v


def resumo(ps):
    base = [[p.get("question"), p.get("header"), p.get("options")] for p in ps]  # rótulo, descrição e prévia
    return hashlib.sha256(json.dumps(base, sort_keys=True).encode("ascii")).hexdigest()  # ordem das chaves não conta


def arquivo_da_anotacao(dados):
    sessao, uso = dados.get("session_id"), dados.get("tool_use_id")
    if not all(isinstance(x, str) and _ID.fullmatch(x) for x in (sessao, uso)):
        return None
    claude = Path(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude").expanduser()
    return claude / "state" / "botao" / f"{sessao}-{uso}"


def anotar(dados):
    arq = arquivo_da_anotacao(dados)
    if not arq:
        return
    arq.parent.mkdir(parents=True, exist_ok=True)
    for velho in arq.parent.iterdir():
        if time.time() - velho.stat().st_mtime > VALIDADE_S:
            velho.unlink()
    arq.write_text(resumo(perguntas(dados)), encoding="ascii")


def conferir_anotacao(dados):
    """True só na primeira vez e para as mesmas perguntas que passaram pelo PreToolUse."""
    arq = arquivo_da_anotacao(dados)
    if not arq:
        return False
    try:
        anotado = arq.read_text(encoding="ascii")
        arq.unlink()
    except OSError:
        return False
    return anotado == resumo(perguntas(dados))


def _nome(chave):
    return limpar(str(chave))[:30]


def defeito_de_formato(p):
    """Por que a pergunta "Ok:" está fora do formato (frase curta, sem dado do agente além de nomes de campo) ou None."""
    texto = p.get("question")
    if not (isinstance(texto, str) and limpar(texto)):
        return "pergunta vazia"
    if not limpar(p["header"][len(MARCA):]):
        return "sem a ação depois de `Ok:` no cabeçalho"
    if any(map(_BIDI.search, textos(p))):
        return "texto com marca de direção (mostraria uma coisa e gravaria outra)"
    if p.get("multiSelect"):
        return "escolha múltipla"
    if len(p["header"]) > LIMITE_CABECALHO:
        return f"cabeçalho com mais de {LIMITE_CABECALHO} caracteres"
    fora = sorted(map(_nome, set(p) - CAMPOS_DA_PERGUNTA))
    if fora:
        return "campo fora da lista na pergunta: " + ", ".join(fora)
    opcoes = p.get("options")
    if not isinstance(opcoes, list) or not all(isinstance(o, dict) for o in opcoes):
        return "opções fora do formato"
    if sorted(map(str, rotulos(p))) != sorted((APROVAR, NEGAR)) or len(opcoes) != 2:
        return f"opções diferentes de `{APROVAR}` e `{NEGAR}`"
    if any("preview" in o for o in opcoes):  # em qualquer opção, mesmo vazia
        return "prévia numa opção"
    fora = sorted({_nome(c) for o in opcoes for c in set(o) - CAMPOS_DA_OPCAO})
    if fora:
        return "campo fora da lista na opção: " + ", ".join(fora)
    return None


def respondeu_aprovar(p, resposta):
    respostas = resposta.get("answers") if isinstance(resposta, dict) else None
    return isinstance(respostas, dict) and respostas.get(p.get("question")) == APROVAR


def recusa(p, resposta, entrada=None):
    """Por que o "Aprovar" dado a uma pergunta "Ok:" não vira ok (None = vira). `entrada` é o tool_input do
    PostToolUse: a tela também pode pôr ali a observação (annotations)."""
    defeito = defeito_de_formato(p)
    if defeito:
        return defeito
    texto = p["question"]
    anotacoes = (resposta.get("annotations"), entrada.get("annotations") if isinstance(entrada, dict) else None)
    # "Aprovar" com observação ("mas só amanhã") ou com prévia não é um ok, venha ela do tool_response ou do tool_input
    for notas in anotacoes:
        nota = (notas.get(texto) if isinstance(notas, dict) else notas) if notas else None
        if nota and not (isinstance(nota, dict) and not any(nota.values())):
            return "observação junto do Aprovar"
    return None


def o_que(p):
    """A pergunta e o que o botão Aprovar dizia que ia fazer, como o dono viu."""
    descricao = next(o.get("description") for o in p["options"] if o["label"] == APROVAR)
    descricao = limpar(descricao) if isinstance(descricao, str) else ""
    return limpar(p["question"]) + (f" ({APROVAR}: {descricao})" if descricao else "")


def config_do_kit():
    try:
        arq = Path(os.environ.get("KIT_CONFIG") or "~/.config/kit/config.json").expanduser()
        lido = json.loads(arq.read_text(encoding="utf-8"))
        return lido if isinstance(lido, dict) else {}
    except (OSError, ValueError):
        return {}


def raiz_do_projeto(cwd, prod, dev=None):
    """A pasta com .git ou docs/ mais próxima da atual; sem projeto, a home (se tiver docs/). Nunca a raiz do disco,
    a produção nem uma pasta de `dev` sem .git e sem docs/ (é projeto: o ok dele não pode virar ok da máquina)."""
    if not isinstance(cwd, str) or not os.path.isabs(cwd) or not os.path.isdir(cwd):
        return None
    atual = Path(os.path.realpath(cwd))
    if isinstance(prod, str) and prod:
        producao = Path(os.path.realpath(os.path.expanduser(prod)))
        if atual == producao or producao in atual.parents:
            return None
    projetos = Path(os.path.realpath(os.path.expanduser(dev))) if isinstance(dev, str) and dev else None
    home = Path(os.path.realpath(os.path.expanduser("~")))
    for pasta in (atual, *atual.parents):
        if pasta == home or pasta == pasta.parent:
            return home if (home / "docs").is_dir() and not (projetos and projetos in atual.parents) else None
        if (pasta / ".git").exists() or (pasta / "docs").is_dir():
            return pasta
    return None


def gravar(raiz, linhas):
    """Acrescenta no fim. Recusa (OSError) se docs/ ou o arquivo forem link para outro lugar."""
    arq = raiz / "docs" / "aprovacoes.md"
    if os.path.realpath(str(arq)) != str(arq):
        raise OSError("docs/aprovacoes.md é um link")
    arq.parent.mkdir(exist_ok=True)
    texto = "".join(linha + "\n" for linha in linhas)
    if arq.is_file() and arq.stat().st_size:
        with arq.open("rb") as f:
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                texto = "\n" + texto
    fd = os.open(str(arq), os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o644)
    with os.fdopen(fd, "ab") as f:
        f.write(texto.encode("utf-8"))
    return arq


def antes(dados):
    ti = dados.get("tool_input")
    if isinstance(ti, dict) and any(ti.get(c) not in (None, "", {}, False) for c in DA_TELA):
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                "permissionDecisionReason": "Bloqueado pelo botao-ok: a pergunta chegou com a resposta preenchida. "
                "Quem responde é o dono, na tela: pergunte só com `questions`."}}
    marcadas = [p for p in perguntas(dados) if marcada(p)]
    if marcadas:
        defeito = next(filter(None, map(defeito_de_formato, marcadas)), None)
        if not defeito and isinstance(ti, dict) and set(ti) - CAMPOS_DO_TOPO:
            defeito = "campo fora da lista no tool_input: " + ", ".join(sorted(map(_nome, set(ti) - CAMPOS_DO_TOPO)))
        if defeito:  # nega antes de aparecer ao dono: um ok que não pode ser gravado não deve nem ser pedido
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                    "permissionDecisionReason": f"Bloqueado pelo botao-ok: a pergunta `Ok:` está fora do formato ({defeito}). "
                    + AJUSTE}}
        if not (dados.get("agent_id") or dados.get("agent_type")):
            anotar(dados)
    return None


def aviso(contexto, tela=None):
    saida = {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": contexto}}
    if tela:
        saida["systemMessage"] = tela
    return saida


def depois(dados):
    if dados.get("agent_id") or dados.get("agent_type"):
        return None
    ps = perguntas(dados)
    if not any(map(marcada, ps)):
        return None
    conferida, resposta = conferir_anotacao(dados), dados.get("tool_response")
    ok, motivos = [], []
    limpa = (conferida and isinstance(resposta, dict)
             and not any(resposta.get(c) for c in ("response", "followUp", "afkTimeoutMs")))
    for p in filter(marcada, ps):
        if not respondeu_aprovar(p, resposta):
            continue  # "Não aprovar" ou sem resposta: nada a gravar e nada a explicar
        motivo = defeito_de_formato(p) or (recusa(p, resposta, dados.get("tool_input")) if limpa else (
            "a pergunta não passou pela conferência antes de aparecer, ou a resposta não veio de um clique limpo"))
        if motivo:
            motivos.append(motivo)
        else:
            ok.append(p)
    recusado = ("o ok não foi gravado: " + "; ".join(dict.fromkeys(motivos)) + ". Pergunte de novo no formato certo."
                if motivos else "")
    if not ok:
        return aviso("botão: nenhuma linha gravada em docs/aprovacoes.md (sem um 'Aprovar' limpo a uma pergunta "
                     "'Ok:' desta chamada). Isso não é um ok.", ("botão: " + recusado) if recusado else None)
    cfg = config_do_kit()
    raiz = raiz_do_projeto(dados.get("cwd"), cfg.get("prod"), cfg.get("dev") or "~/dev")
    if not raiz:
        msg = "botão: ok não registrado, a pasta atual é de produção ou não há projeto (com .git ou docs/) nem ~/docs."
        return aviso(msg + " Entre na pasta do projeto e pergunte de novo.", msg)
    dono = limpar(str(cfg.get("dono") or "").replace('"', "")) or "dono"
    hoje = datetime.date.today().isoformat()
    acoes = [limpar(p["header"][len(MARCA):]) for p in ok]
    try:
        na_maquina = raiz == Path(os.path.realpath(os.path.expanduser("~")))
        projeto = "máquina: " + limpar(os.path.realpath(dados["cwd"])) if na_maquina else limpar(raiz.name)
        arq = gravar(raiz, [f'{hoje} | {acao} | [{projeto}] {o_que(p)} | "ok {dono}" | botão'
                            for acao, p in zip(acoes, ok)])
    except OSError as e:
        msg = f"botão: ok não registrado ({limpar(str(e))})."
        return aviso(msg, msg)
    msg = f"botão: ok registrado ({', '.join(acoes)}) em {arq}" + (f". Outra pergunta: {recusado}" if recusado else "")
    return aviso(msg, msg)


def main():
    try:
        dados = json.load(sys.stdin)
    except Exception:
        return
    if not isinstance(dados, dict) or dados.get("tool_name") != "AskUserQuestion":
        return
    tratar = {"PreToolUse": antes, "PostToolUse": depois}.get(dados.get("hook_event_name"))
    saida = tratar(dados) if tratar else None
    if saida:
        print(json.dumps(saida, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # erro aqui nunca trava a sessão; sem anotação ou sem gravação, não existe ok
