---
name: grill
description: Pressionar um plano, ideia ou decisão com rodadas de perguntas pela ordem de dependência, cada uma com a resposta recomendada, até não sobrar decisão que mude o resultado. Use quando o dono pedir "me questiona", "grill", "pressiona a ideia", ou quando o brainstorm tiver decisão cara ou arriscada em aberto. Inspirada no grill-me de Matt Pocock, com parada e registro.
---
# Grill

Objetivo: achar as decisões que o dono ainda não tomou, sem cansar e sem perder o que foi decidido.

1. **Código e documentos primeiro.** Se uma pergunta pode ser respondida lendo o projeto, leia em vez de perguntar.
2. **Árvore de decisões.** Liste para você as decisões que mudam custo, comportamento ou risco, e o que depende do quê.
   Ignore o que dá para mudar depois sem custo.
3. **Rodadas.** Cada rodada pergunta só as decisões já decidíveis (as que dependiam delas estão respondidas), até 4,
   pela ferramenta de perguntas (AskUserQuestion). Cada pergunta: opções em linguagem simples, a recomendada primeiro
   com o motivo em poucas palavras, e o que muda se ele escolher outra.
   Depende do cliente final: título "Cliente" e opção "Perguntar ao cliente"; siga com a recomendada como suposição.
4. **Discorde** quando a resposta tiver risco claro (dinheiro, segurança, usuário confuso, regra fixa no código). Diga o
   risco e a saída numa linha.
5. **Parada.** Pare quando a próxima rodada só teria decisões baratas de mudar, ou depois de 3 rodadas. O que sobrou
   vira suposição com a resposta recomendada.
6. **Registro.** Grave `docs/DECISOES_<assunto>.md`: decisões, suposições e riscos aceitos, uma linha cada.
   Mostre ao dono só o resumo em até 8 linhas e a próxima ação (normalmente o `brainstorm` passo 6, o PLANO).

Nunca construa no meio do grill.
