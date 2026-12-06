---
name: economia
description: Fechar a etapa atual — suíte, ESTADO/HISTORICO, checagem de nada solto e linha única do /clear.
effort: low
---
# Protocolo de economia e fechamento de etapa

Objetivo: fechar a sprint com contexto limpo, estado persistido e sem perguntas soltas.

## Checagem obrigatória (nada solto)
Antes de emitir a linha final de `/clear`:
1. **Perguntas e decisões:** toda pergunta em aberto, dúvida ou decisão pendente da conversa foi gravada no `docs/ESTADO_*.md` (seção "Falta" ou "Decisões"). Nada de fazer pergunta na mensagem final do /clear.
2. **Suíte rodada:** teste executado e contagem gravada no ESTADO.
3. **ESTADO enxuto:** reescrito em máx. ~40 linhas (`titulo:`, `ultimo:` e `atualizado:` em dia). Cada item do "## Falta" fica só com status atual + próxima ação (≤700 caracteres); decisão/número/causa já resolvida é movida na hora, datada, para `docs/HISTORICO_*.md`, com uma linha de link no lugar. `mapa.py checar` aponta item e arquivo passados do limite. Lugar: projeto guarda ESTADO/HISTORICO/PLANO/PEDIDO em `docs/cerebro/` (fechado → `docs/cerebro/arquivo/`), `docs/` só doc de produto; global fica em `~/docs` (PLANO executado → `arquivo/planos/`, anexos → `anexos/`).
   **Campos do Kanban (ITIL-lite):** no cabeçalho, `tipo:` (incidente · problema · mudanca · requisicao), `dono:` (quem faz, padrão claude), `aprova:` (quem dá o ok; padrão: o dono da máquina) e `aguarda:` (dono · terceiro · vazio quando ninguém trava). É o campo `aguarda:` que põe o cartão na coluna Aguardando.
4. **HISTORICO:** log da etapa acrescentado ao final de `docs/HISTORICO_*.md`.
5. **Memória:** só lição de conduta; índice `MEMORY.md` ≤4k (`wc -c`), uma linha por memória, agrupado por tema; revogada → `memory/arquivo/` + linha em `arquivo/LEIA.md`; sem órfã (toda memória com linha no índice).
6. **Linha do /clear (no FIM da resposta, última coisa; /clear não aparece em outro ponto):** pendência → "👉 Digite `/clear` e cole (mudou algo? cole e, na mesma mensagem, diga o que mudou):" e, na linha seguinte, bloco de código (três crases) só com `continuar <projeto> <assunto exato>` — nunca solto no texto; fechado → "👉 Digite `/clear` e mande o próximo pedido", sem bloco.



## Retomada
Seguir o hook de início: "continuar" sem assunto → lista numerada (oferecer ver 10 · 15 · todos) e perguntar o número, sem ler arquivo. ESTADO sem pendência → dizer e pedir o próximo pedido. ESTADO >60 linhas ou >6.000 caracteres (LONGO) → enxugar antes de seguir.
