---
name: brainstorm
description: Desenho de funcionalidade nova ou mudança de fluxo antes de qualquer código — perguntas curtas com resposta recomendada, caminhos com recomendação, um único PLANO e um ok. Brainstorm do dono, adaptado do kit v2.3.
effort: high
---
# Brainstorm enxuto

Objetivo: o dono reconhecer e aprovar O QUE será feito antes de qualquer código, com o mínimo de idas e voltas.

## Fluxo
1. **Contexto primeiro, barato.** Leia só o necessário (`docs/RETOMADA.md`, `docs/REGRAS_PRODUTO.md`, arquivos do fluxo
   afetado via grep). Pedido que junta vários subsistemas independentes: diga isso e proponha a ordem; desenhe só o primeiro.
2. **Entendimento em 3–5 linhas.** Objetivo, restrições e critério de pronto. Separe "você disse" de "estou supondo".
3. **Perguntas: só as que mudam o desenho, uma rodada por vez.** Numa rodada vão só as que já dá para decidir
   (nenhuma depende de outra ainda aberta), até 4, pela ferramenta de perguntas (AskUserQuestion), cada uma com a
   recomendada primeiro. Não pergunte o que dá para descobrir no código ou decidir por padrão sensato: decida e diga.
   - Tela ou layout: em vez de perguntar, mostre um rascunho rápido (o `dev-front` faz) e deixe o dono corrigir.
   - Caso de borda (data, valor zero, permissão, dois usuários ao mesmo tempo): não pergunte; vira critério de aceite e
     teste. Pergunte só quando for regra de negócio sem padrão óbvio.
   - Depende do cliente: veja "Cliente" abaixo.
4. **2–3 caminhos só quando houver escolha real**, com o custo e o risco de cada um em uma linha e a recomendação à frente.
   Corte o que não serve ao objetivo.
5. **Desenho curto:** arquivos, fluxo de dados, erros, como testar. Se toca login, permissão, dado externo,
   pagamento ou servidor: 2–3 linhas de risco (dado sensível, quem acessa, pior caso) dentro do próprio desenho.
6. **Um documento:** `docs/PLANO_<assunto>.md` com o desenho, as suposições em aberto e tarefas pequenas (arquivos,
   critério de aceite, teste, dono: `dev-front`, `dev-back` ou gerente). Sem spec separada; o desenho não se repete no chat.
7. **Um ok.** Mostre o plano em poucas linhas; a aprovação é o ok. Depois siga com a skill `entrega`, sem perguntar de novo.

## Cliente
Pergunta cuja resposta é do cliente final: marque o título com "Cliente" e inclua a opção "Perguntar ao cliente".
Não escreva mensagem para o cliente; o dono faz essa ponte. Não trave: siga com a resposta recomendada como
suposição, anote no PLANO em "Suposições em aberto" e corrija quando o dono trouxer a resposta.

Pressionar a ideia mais a fundo antes do PLANO: skill `grill`.
Sinais de erro: escrever código antes do ok; listar opções sem recomendar; plano com "TBD"; travar esperando o cliente.
