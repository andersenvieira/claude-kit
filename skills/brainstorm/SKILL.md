---
name: brainstorm
description: Desenho de funcionalidade nova ou mudança de fluxo antes de qualquer código — perguntas curtas, caminhos com recomendação, um único PLANO e um ok. Brainstorm do dono, adaptado do kit v2.3.
effort: high
---
# Brainstorm enxuto

Objetivo: o dono reconhecer e aprovar O QUE será feito antes de qualquer código, com o mínimo de idas e voltas.

## Fluxo
1. **Contexto primeiro, barato.** Leia só o necessário (`docs/RETOMADA.md`, `docs/REGRAS_PRODUTO.md`, arquivos do fluxo
   afetado via grep). Pedido que junta vários subsistemas independentes: diga isso e proponha a ordem; desenhe só o primeiro.
2. **Entendimento em 3–5 linhas.** Objetivo, restrições e critério de pronto. Separe "você disse" de "estou supondo".
3. **Perguntas: só as que mudam o desenho, uma por vez**, de preferência múltipla escolha (AskUserQuestion) com a
   recomendada primeiro. Não pergunte o que dá para descobrir no código ou decidir por padrão sensato: decida e diga.
   Regra de negócio nova ou caso de borda (datas, valores, permissões): chame o `analista`.
4. **2–3 caminhos só quando houver escolha real**, com o custo e o risco de cada um em uma linha e a recomendação à frente.
   Corte o que não serve ao objetivo.
5. **Desenho em chat, curto:** arquivos, fluxo de dados, erros, como testar. Se toca login, permissão, dado externo,
   pagamento ou servidor: 2–3 linhas de risco (dado sensível, quem acessa, pior caso) dentro do próprio desenho.
6. **Um documento:** `docs/PLANO_<assunto>.md` com o desenho aprovado e tarefas pequenas (arquivos de cada uma,
   critério de aceite, teste, dono: `dev-front`, `dev-back` ou gerente). Sem spec separada.
7. **Um ok.** Mostre o plano em poucas linhas (no modo plano, se estiver nele); a aprovação é o ok.
   Depois grave o PLANO e siga com a skill `entrega`, sem perguntar de novo.

Sinais de erro: escrever código antes do ok; perguntar várias coisas numa mensagem; listar opções sem recomendar; plano com "TBD".
