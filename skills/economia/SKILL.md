---
name: economia
description: Fechar a etapa atual — suíte, ESTADO/HISTORICO, checagem de nada solto e linha única do /clear.
---
# Protocolo de economia e fechamento de etapa

Objetivo: fechar a sprint com contexto limpo, estado persistido e sem perguntas soltas.

## Checagem obrigatória (nada solto)
Antes de emitir a linha final de `/clear`:
1. **Perguntas e decisões:** toda pergunta em aberto, dúvida ou decisão pendente da conversa foi gravada no `docs/ESTADO_*.md` (seção "Falta" ou "Decisões"). Nada de fazer pergunta na mensagem final do /clear.
2. **Suíte rodada:** teste executado e contagem gravada no ESTADO.
3. **ESTADO enxuto:** reescrito em máx. ~40 linhas (`titulo:`, `ultimo:` e `atualizado:` em dia).
   **Campos do Kanban (ITIL-lite):** no cabeçalho, `tipo:` (incidente · problema · mudanca · requisicao), `dono:` (quem faz, padrão claude), `aprova:` (quem dá o ok; padrão: o dono da máquina) e `aguarda:` (dono · terceiro · vazio quando ninguém trava). É o campo `aguarda:` que põe o cartão na coluna Aguardando.
4. **HISTORICO:** log da etapa acrescentado ao final de `docs/HISTORICO_*.md`.
5. **Memória:** só lição de conduta; índice `MEMORY.md` ≤4k (`wc -c`), uma linha por memória, agrupado por tema; revogada → `memory/arquivo/` + linha em `arquivo/LEIA.md`; sem órfã (toda memória com linha no índice).
6. **Linha final:** pendência → "Digite `/clear` e depois `continuar <assunto>`."; fechado → "Etapa fechada. Digite `/clear` e mande o próximo pedido direto."

## Retomada
Seguir o hook de início: "continuar" sem assunto → lista numerada (oferecer ver 10 · 15 · todos) e perguntar o número, sem ler arquivo. ESTADO sem pendência → dizer e pedir o próximo pedido. ESTADO >60 linhas (LONGO) → enxugar antes de seguir.
