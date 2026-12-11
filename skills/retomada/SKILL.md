---
name: retomada
description: Parar no meio de um trabalho e retomar depois sem perder o fio. Use quando o dono disser "vou parar", "salva onde estamos", "continua de onde paramos", ou ao abrir uma sessão num projeto com docs/RETOMADA.md.
---
# Retomada

## Ao parar
Grave (ou substitua) `docs/RETOMADA.md` no projeto, com no máximo 20 linhas:
- **Objetivo:** o que o dono quer, em 1 linha.
- **Feito:** o que já está pronto e verificado (com o commit ou o arquivo).
- **Em andamento:** a tarefa atual e onde parou.
- **Próximo passo:** a próxima ação concreta.
- **Decisões:** o que foi decidido e por quê (só o que não está no código).
- **Em aberto:** perguntas para o dono.
Faça commit do arquivo no branch de trabalho. Depois diga ao dono que pode limpar a conversa com `/clear`.

## Ao retomar
1. Leia `docs/RETOMADA.md`, `git status` e `git log -5`.
2. Confira se o "Feito" ainda vale (o teste ainda passa? o arquivo ainda existe?).
3. Diga ao dono em até 3 linhas onde estamos e qual é o próximo passo recomendado.

Não copie o arquivo inteiro na conversa; leia só o que a próxima ação precisa.
