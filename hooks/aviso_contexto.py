#!/usr/bin/env python3
"""UserPromptSubmit: avisa o GERENTE (so o modelo le, via additionalContext) quando a
conversa passa de uma faixa de contexto (padrao 150k e 200k tokens). Cada faixa 1 vez por sessao (marca por
session_id; a marca zera quando o contexto cai abaixo da 1a faixa, ex.: depois de compactar). O texto pede
'/clear em 1 linha no ponto natural' e nao tem percentual nem numero (R17). Faixas: KIT_AVISO_FAIXAS="150000,200000"
('0' desliga; valor invalido volta ao padrao). Se o freio de pausa vai barrar esta mensagem, espera a proxima.
Erro ou entrada invalida: sai 0 sem efeito."""
import json
import math
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kit_ctx as k

FAIXAS_PADRAO = (150000, 200000)
PISO_FAIXA = 1000
TEXTOS = (
    "Aviso interno, não repita ao dono: a conversa já está grande. Deixe o ESTADO em dia e, no ponto natural "
    "(quando fechar a tarefa em curso), peça /clear em 1 linha, com a frase de retomada. Não interrompa o que está "
    "em andamento.",
    "Aviso interno, não repita ao dono: a conversa está bem grande. No primeiro ponto natural, se possível ao "
    "fim desta resposta, peça /clear em 1 linha, com a frase de retomada (continuar <tema>). O ESTADO precisa estar "
    "em dia antes.",
)


def faixas():
    """(faixa1, faixa2) em tokens; () se desligado ('0'); padrao se ausente ou invalido."""
    bruto = os.environ.get("KIT_AVISO_FAIXAS", "").strip()
    if not bruto:
        return FAIXAS_PADRAO
    if bruto == "0":
        return ()
    try:
        a, b = (float(x) for x in bruto.split(","))
    except ValueError:
        return FAIXAS_PADRAO
    if not (math.isfinite(a) and math.isfinite(b)) or a < PISO_FAIXA or b <= a:
        return FAIXAS_PADRAO
    return (int(a), int(b))


def freio_vai_barrar(prompt, parado_s, ctx):
    """True se o freio de pausa barra esta mensagem (pausa longa e contexto grande, sem 'seguir:')."""
    prompt = (prompt or "").strip()
    if not prompt or re.match(r"/[\w:-]+(\s|$)", prompt) or re.match(r"\W*seguir\b", prompt, re.I):
        return False
    return (parado_s / 60 > k.numero("FREIO_PAUSA_MIN", 55.0, 1.0)
            and ctx > k.numero("FREIO_CTX_MIN", 100000.0, 1000.0))


def decidir(dados, agora=None, linhas=None):
    """Texto do aviso ou None."""
    if not isinstance(dados, dict):
        return None
    sid = dados.get("session_id")
    lim = faixas()
    if not k.sid_valido(sid) or not lim:
        return None
    if linhas is None:
        linhas = k.ler_cauda(dados.get("transcript_path"))
        if linhas is None:
            return None
    r = k.ultimo_contexto(linhas)
    if not r:
        return None
    ts, ctx, _ = r
    atual = k.marca_ler("aviso", sid).get("faixa")
    atual = atual if isinstance(atual, int) and not isinstance(atual, bool) else 0
    if ctx < lim[0]:
        if atual:
            k.marca_gravar("aviso", sid, {"faixa": 0}, hook="aviso_contexto")  # compactou: a faixa vale de novo
        return None
    agora = time.time() if agora is None else agora
    if freio_vai_barrar(dados.get("prompt"), agora - ts, ctx):
        return None
    nova = 2 if ctx >= lim[1] else 1
    if nova <= atual or not k.marca_gravar("aviso", sid, {"faixa": nova}, hook="aviso_contexto"):
        return None
    return TEXTOS[nova - 1]


def main():
    k.preparar_saida()
    try:
        dados = k.ler_entrada()
        txt = decidir(dados) if dados else None
    except Exception as e:
        k.log_erro("aviso_contexto", f"{type(e).__name__}: {e}")
        return
    if txt:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                                 "additionalContext": txt}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
    sys.exit(0)
