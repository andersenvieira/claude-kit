#!/usr/bin/env python3
"""UserPromptSubmit: quando o pedido cita um projeto (nome da pasta ou apelido), acrescenta UMA linha
curta (até 350 caracteres) com onde ele fica, onde parou e onde está o "Falta" de uma frente, e grava o evento
`pedido` no diário do projeto (kit_diario; só com pasta de desenvolvimento; o texto do pedido só entra se o
config.json tiver "diario_pedido_texto": true). Se a sessão já trabalha em A e a fala cita B, avisa para anotar em B.
Texto que não é do dono (mensagem de outro agente, aviso do sistema) não gera nada.
Não cita projeto nenhum: não acrescenta nada. Custo: zero token de modelo; só lê arquivos pequenos.
Precisa da pasta kit/ do kit ao lado da pasta hooks/ (~/.claude/kit)."""
import json
import os
import sys
from pathlib import Path

for _f in (sys.stdin, sys.stdout):
    try:
        _f.reconfigure(encoding="utf-8")
    except Exception:
        pass

KIT = Path(__file__).resolve().parent.parent / "kit"
sys.path.insert(0, str(KIT))
MAX_PROJETOS = 3


def projeto_da_sessao(lista, cwd, sessao):
    """Nome do projeto em que a sessão trabalha: o da pasta dela; senão o do último `mudou` ou `comecou` dela no diário."""
    import kit_diario
    atual = os.path.realpath(cwd) if isinstance(cwd, str) and cwd else ""
    for p in lista:
        if p["dev"] and atual:
            raiz = os.path.realpath(p["dev"])
            if atual == raiz or atual.startswith(raiz + os.sep):
                return p["nome"]
    for nome, ev in kit_diario.da_sessao(sessao):
        if ev["e"] in ("mudou", "comecou"):
            return nome
    return ""


def registrar_pedidos(achados, texto, sessao, cfg):
    import kit_diario
    if not kit_diario.ligado():
        return
    for p, _ in achados:
        if not p["dev"]:
            continue  # só em produção: nunca no diário
        campos = {}
        imp = kit_diario.impressao(p["dev"])
        if imp:
            campos["i"] = imp["i"]
        if cfg.get("diario_pedido_texto") is True:
            campos["t"] = kit_diario.trecho(texto)
        kit_diario.registrar(p["nome"], "pedido", sessao, **campos)


def main():
    try:
        dados = json.load(sys.stdin)
        texto = (dados.get("prompt") or "").strip()
        if not texto or texto.startswith("/"):
            return
    except Exception:
        return  # o hook nunca atrapalha o pedido
    try:
        from kit_projetos import citados, config, fala_do_dono, linha_curta, projetos
        if not fala_do_dono(texto):
            return  # mensagem de outro agente ou do sistema: não cita projeto "pelo dono"
        cfg, sessao = config(), dados.get("session_id")
        sessao = sessao if isinstance(sessao, str) else ""
        lista = projetos(cfg)
        achados, ambiguos = citados(texto, lista)
        achados = achados[:MAX_PROJETOS]
        linhas = [f"[kit] '{a}' serve para {' e '.join(ns)}: pergunte qual antes de ler." for a, ns in ambiguos.items()]
        linhas += [linha_curta(p, fr) for p, fr in achados]
    except Exception:
        return
    try:
        registrar_pedidos(achados, texto, sessao, cfg)
        atual = projeto_da_sessao(lista, dados.get("cwd"), sessao) if achados else ""
        linhas += [f"[kit] Sessão em {atual}; assunto de {p['nome']}: anote com `kit anotar {p['nome']}`; "
                   "troque só se o dono pedir." for p, _ in achados if atual and p["nome"] != atual]
    except Exception:
        pass  # o diário nunca atrapalha o pedido
    if not linhas:
        return
    linhas.append("[kit] Leia só as linhas indicadas (Read com offset e limit), não o arquivo inteiro.")
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                             "additionalContext": "\n".join(linhas)}}, ensure_ascii=False))


main()
sys.exit(0)
