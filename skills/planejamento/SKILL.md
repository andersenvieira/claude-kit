---
name: planejamento
description: Planejar funcionalidade nova ou mudança de fluxo antes de qualquer código - perguntas curtas com resposta recomendada, caminhos com recomendação, um plano só e um ok. Use quando o dono pedir algo novo ("quero que o sistema...", "vamos fazer", "como ficaria"), antes de programar.
effort: high
---
# Planejamento

Objetivo: o dono reconhecer e aprovar O QUE será feito antes de qualquer código, com o mínimo de idas e voltas.

## Fluxo
1. **Contexto primeiro, barato.** Leia só o necessário (a linha do projeto que o kit mostra, `docs/requisitos.md`,
   o Falta da frente e os arquivos do fluxo afetado via grep). Pedido que junta vários subsistemas independentes: diga isso e proponha a ordem; desenhe só o primeiro.
2. **Entendimento em 3–5 linhas.** Objetivo, restrições e critério de pronto. Separe "você disse" de "estou supondo".
3. **Perguntas: só as que mudam o desenho, uma rodada por vez.** Numa rodada vão só as que já dá para decidir
   (nenhuma depende de outra ainda aberta), até 4, pela ferramenta de perguntas (AskUserQuestion), cada uma com a
   recomendada primeiro. Não pergunte o que dá para descobrir no código ou decidir por padrão sensato: decida e diga.
   - Tela ou layout: em vez de perguntar, mostre um rascunho rápido (o `dev` faz, carregando a skill `frontend`) e deixe o dono corrigir.
   - Caso de borda (data, valor zero, permissão, dois usuários ao mesmo tempo): não pergunte; vira critério de aceite e
     teste. Pergunte só quando for regra de negócio sem padrão óbvio.
   - Depende do cliente: veja "Cliente" abaixo.
4. **2–3 caminhos só quando houver escolha real**, com o custo e o risco de cada um em uma linha e a recomendação à frente.
   Corte o que não serve ao objetivo.
5. **Desenho curto:** arquivos, fluxo de dados, erros, como testar. Se toca login, permissão, dado externo,
   pagamento ou servidor: 2–3 linhas de risco (dado sensível, quem acessa, pior caso) dentro do próprio desenho.
6. **Um documento:** crie a frente com `kit frente <nome> <resumo>` e grave `docs/plano-<nome>.md` com o desenho, as suposições em aberto e tarefas pequenas (arquivos,
   critério de aceite, teste, dono: `dev` ou gerente). Sem spec separada; o desenho não se repete no chat.
   Liste o plano em `## Documentos` do `docs/situacao.md` e ponha as tarefas no `## Falta` da frente.
7. **Um ok.** Mostre o plano em poucas linhas; a aprovação é o ok. Depois siga com a skill `desenvolvimento`, sem perguntar de novo.

## Cliente
Pergunta cuja resposta é do cliente final: marque o título com "Cliente" e inclua a opção "Perguntar ao cliente".
Não escreva mensagem para o cliente; o dono faz essa ponte. Não trave: siga com a resposta recomendada como
suposição, anote no plano em "Suposições em aberto" e corrija quando o dono trouxer a resposta.

Pressionar a ideia mais a fundo antes do plano: skill `requisitos`.
Ideia fora do pedido atual: 1 linha em `~/docs/ideias/CAIXA.md`. Na triagem semanal, só vira plano o que tem problema medido, tira algo equivalente e é testado por 2 semanas.
Sinais de erro: escrever código antes do ok; listar opções sem recomendar; plano com "TBD"; travar esperando o cliente.
