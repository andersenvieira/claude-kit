---
name: executar
description: Executar um docs/PLANO_*.md já aprovado — despacha as tarefas para agentes baratos, faz a revisão única no fim e fecha a etapa.
effort: medium
---
# Executar plano aprovado

Pré-requisito: plano aprovado ("ok" ou ExitPlanMode aceito). Sem perguntar de novo.

## Ficha do pedido (5 linhas antes de despachar)
Toda execução de plano abre com a ficha de 5 linhas:
1. **Entendi assim:** tarefas do PLANO aprovado a executar nesta etapa.
2. **O que já existe:** caminho de `docs/PLANO_*.md`, código base e testes existentes.
3. **Ferramentas:** agentes (`mecanico`/`implementador`/eu), scripts de teste e verificação.
4. **O que falta decidir:** nada novo (decisão arquitetural fora do plano volta para mim).
5. **Critério de pronto:** todas as tarefas concluídas, suíte completa passando e diff revisado.

## Fluxo
1. **Ler o PLANO uma vez** e montar a fila de tarefas com dono: eu (≤2 arquivos ou decisão fina),
   `mecanico` (Haiku, repetitivo com instrução exata) ou `implementador` (Sonnet, código).
2. **Despachar.** Prompt do agente: caminho do PLANO, número da tarefa, arquivos que são dele, teste dele.
   Paralelo só com arquivos disjuntos; tarefas paralelas no mesmo repositório rodam com `isolation: "worktree"` no Agent (cada uma na sua cópia, sem pisar na outra). Agente que trava ou pede decisão fora do plano volta para mim.
3. **Revisão única no fim (prova antes de "pronto":** comando rodado + saída curta, sempre mostrados): `git diff --stat` + leitura do diff, suíte completa (`| tail -5`),
   verificação por script do critério de sucesso. Plano com etiqueta `seg`: a revisão passa pela
   skill `engenharia-segura` antes de fechar. Corrigir eu mesmo o que for pequeno.
   Leitura do diff em dois blocos separados, sem misturar: (a) PLANO: o que faltou, o que entrou sem pedir, o que parece feito mas está errado, citando a linha do PLANO; (b) padrão do código ao redor.
4. **Fechar:** marcar tarefas feitas no PLANO, ESTADO/HISTORICO e a linha do /clear.
   PLANO todo executado vai para `arquivo/` (projeto: `docs/cerebro/arquivo/`; global: `~/docs/arquivo/planos/`).
   Publicar em produção (script de deploy do projeto, qualquer que seja) só se o usuário pedir.

Sinais de erro: agente de execução em Opus (Opus só arquiteto/revisor-seg); dois agentes no mesmo arquivo; revisor por tarefa; dizer "pronto" sem suíte.
