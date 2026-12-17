#!/usr/bin/env python3
"""Stop: grava o andamento sem depender do modelo lembrar.
Se, depois da hora do ESTADO da sessao, houve Edit/Write (trabalho novo), pede UMA rodada para o modelo gravar a
secao 'Falta' em 3 linhas. Sem trabalho novo, nao faz nada. Nunca entra em laco: nao age com stop_hook_active,
bloqueia no maximo uma vez ate haver trabalho novo (marca por session_id) e deixa 20 min (configuravel) desde a
ultima gravacao. Sem ESTADO editado na sessao, mas com ESTADO ja existente que a sessao leu ou citou, pede para
ATUALIZAR o do mesmo assunto (Edit) e so criar arquivo novo se nenhum for do assunto (ESTADO que a sessao nao tocou
nao e oferecido, pode ser de outro assunto; o pedido de arquivo novo so lembra de atualizar o do mesmo assunto); nunca sobrescrever o de outro
assunto (o guarda-docs barra Write sobre ESTADO existente e troca de `assunto:`). Projeto com docs/situacao.md fica com o situacao-em-dia.py. Qualquer erro: sai 0 sem efeito."""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kit_ctx as k

PADRAO_INTERVALO_MIN = 20.0
MAX_CANDIDATOS = 3


def projeto_com_situacao(cwd):
    """True se cwd (ou uma pasta acima, sem contar a HOME) tem docs/situacao.md: la manda o situacao-em-dia."""
    if not isinstance(cwd, str) or not cwd:
        return False
    home = Path.home()
    p = Path(cwd)
    for q in [p, *list(p.parents)[:6]]:
        if q == home or q == Path(q.anchor):
            break
        if (q / "docs" / "situacao.md").is_file():
            return True
    return False


def candidatos_do_assunto(linhas):
    """ESTADO ja existentes que a SESSAO leu ou citou (Read ou Bash): e a unica prova de que sao do assunto dela
    (o reinjetar_estado usa o mesmo criterio). No maximo MAX_CANDIDATOS, o mais novo primeiro. ESTADO que a sessao
    nao tocou nunca e oferecido: pode ser de outro assunto. O guarda-docs barra a troca de `assunto:` e o Write
    sobre ESTADO existente."""
    return [p for _, p in k.estados_da_sessao(linhas, ("Read", "Bash"))][:MAX_CANDIDATOS]


def texto_do_pedido(alvo, secoes, existe, candidatos=()):
    """Pedido do Stop (R9): atualiza o que ja existe, sem podar nada e sem segredo."""
    alvo = k.mostrar_caminho(alvo)
    fim = " Sem senha nem token no arquivo. Depois responda só 'Andamento gravado.', sem repetir o conteúdo."
    if not existe:
        if candidatos:
            lista = ", ".join(k.mostrar_caminho(c) for c in candidatos)
            return ("Antes de encerrar, grave o andamento. Se o trabalho desta sessão é do mesmo assunto de um destes "
                    f"ESTADO que já existem ({lista}), atualize esse com Edit (não Write): no topo de 'Falta', até 3 "
                    "linhas do que falta e o próximo passo, e 'ultimo:', 'atualizado:' e 'resumo:' do cabeçalho, "
                    "sem trocar o 'assunto:' e sem apagar o que já está lá. "
                    f"Só se nenhum for do mesmo assunto, crie {alvo} com a seção '## Falta' em 3 linhas e o "
                    "cabeçalho com assunto, titulo, ultimo, atualizado, resumo e status. "
                    "Não apague nem sobrescreva ESTADO de outro assunto." + fim)
        return (f"Antes de encerrar, crie {alvo} com a seção '## Falta' em 3 linhas (o que falta e o próximo passo) "
                "e o cabeçalho com assunto, titulo, ultimo, atualizado, resumo e status. "
                "Se você já sabe de um ESTADO do mesmo assunto desta sessão, atualize esse com Edit (não Write), sem "
                "trocar o 'assunto:', em vez de criar outro. Não apague nem sobrescreva ESTADO de outro assunto." + fim)
    cab = ("Use Edit (não Write) e atualize 'ultimo:', 'atualizado:' e 'resumo:' do cabeçalho. "
           "Não apague nem resuma o que já está lá.")
    if secoes:
        return (f"Antes de encerrar, grave o andamento em {alvo}: em cada seção que já existe ({', '.join(secoes)}) "
                "acrescente no topo até 3 linhas do que mudou nesta tarefa (em Falta: o que falta e o próximo passo). "
                + cab + fim)
    return (f"Antes de encerrar, grave o andamento em {alvo}: crie no fim dele só a seção '## Falta' com até 3 linhas "
            "(o que falta e o próximo passo), no topo dela. " + cab + fim)


def decidir(dados, agora=None, linhas=None):
    """Texto do bloqueio ou None (deixa passar)."""
    if not isinstance(dados, dict) or dados.get("stop_hook_active") or dados.get("session_crons"):
        return None
    sid = dados.get("session_id")
    if not k.sid_valido(sid) or projeto_com_situacao(dados.get("cwd")):
        return None
    if linhas is None:
        linhas = k.ler_cauda(dados.get("transcript_path"))
        if linhas is None:
            return None
    trabalho = [ts for ts, p in k.edicoes(linhas) if k.trabalho_relevante(p)]
    if not trabalho:
        return None
    agora = time.time() if agora is None else agora
    proprios = k.estados_da_sessao(linhas)
    ref = proprios[0][0] if proprios else 0.0
    marca = k.marca_ler("estado", sid).get("ts")
    if isinstance(marca, (int, float)) and not isinstance(marca, bool):
        ref = max(ref, float(marca))
    if max(trabalho) <= ref:
        return None  # nada novo desde a ultima gravacao ou desde o ultimo pedido
    if ref and agora - ref < k.numero("KIT_ESTADO_INTERVALO_MIN", PADRAO_INTERVALO_MIN, 0.0) * 60:
        return None
    if not k.marca_gravar("estado", sid, {"ts": agora}, hook="estado_em_dia"):
        return None  # sem como lembrar que ja pediu: melhor nao pedir (evita pedir de novo a cada Stop)
    if proprios:
        secoes = k.secoes_do_estado(k.ler_texto(proprios[0][1]) or "")
        return k.sem_pct(texto_do_pedido(proprios[0][1], secoes, True))
    return k.sem_pct(texto_do_pedido(k.estado_dir() / "ESTADO_<TEMA>.md", [], False, candidatos_do_assunto(linhas)))


def main():
    k.preparar_saida()
    try:
        dados = k.ler_entrada()
        txt = decidir(dados) if dados else None
    except Exception as e:
        k.log_erro("estado_em_dia", f"{type(e).__name__}: {e}")
        return  # o hook nunca derruba a sessao
    if txt:
        print(json.dumps({"decision": "block", "reason": txt}, ensure_ascii=False))


if __name__ == "__main__":
    main()
    sys.exit(0)
