---
name: retomada
description: Parar no meio de um trabalho e retomar depois sem perder o fio. Use quando o dono disser "vou parar", "salva onde estamos", "continua de onde paramos", "onde paramos no <projeto>".
---
# Retomada

A situação mora em `docs/situacao.md` (índice curto) e `docs/frentes/<nome>.md` (uma por frente). Sem índice no
projeto: `kit iniciar`. Sem frente para o trabalho atual: `kit frente <nome> <resumo>`.

## Ao parar
Atualize só a frente em que trabalhou:
- **Feito:** o que ficou pronto e verificado (com o commit ou o arquivo).
- **Falta:** a próxima ação concreta primeiro; o que já foi feito sai daqui.
- **Decisões:** o que foi decidido e por quê (só o que não está no código).
- **Em aberto:** perguntas para o dono.
- Cabeçalho: `atualizado:` com a data de hoje e `resumo:` em 1 linha. Mude o status no índice se mudou na frente.
Resolvido e antigo sai para `docs/historico.md`: a frente fica abaixo de 80 linhas. Faça commit no branch de trabalho. Depois diga ao dono que pode limpar a conversa com `/clear`.

## Ao retomar
1. Use a linha que o kit mostra ao citar o projeto (ou `kit onde <projeto>`). Leia só o `## Falta` da frente
   pelas linhas indicadas, mais `git status` e `git log -5`.
2. Confira se o "Feito" ainda vale (o teste ainda passa? o arquivo ainda existe?).
3. Diga ao dono em até 3 linhas onde estamos e qual é o próximo passo recomendado.

Não copie o arquivo inteiro na conversa; leia só o que a próxima ação precisa.
