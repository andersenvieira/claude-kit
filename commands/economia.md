---
description: Fechar a etapa atual — suíte, ESTADO/HISTORICO, checagem de nada solto e a linha do /clear (regras completas no CLAUDE.md)
---
Feche a etapa atual conforme a seção 7 do CLAUDE.md global: rode a suíte e registre o número, reescreva
`docs/ESTADO_*.md` (máx. ~40 linhas), acrescente ao `docs/HISTORICO_*.md` e termine com a linha única do
`/clear` no FIM da resposta (formato no item 6 da skill `economia`: "👉 Digite `/clear` e cole…" + bloco
só com `continuar <projeto> <assunto>` quando há pendência). Não comece nada novo.

Checagem obrigatória (nada solto): toda pergunta em aberto, dúvida de arquitetura e decisão pendente da conversa vai registrada no `docs/ESTADO_*.md` antes da linha final do `/clear`. Nenhuma pergunta fica solta na resposta do /clear.

No cabeçalho do ESTADO, atualize sempre `titulo:` (nome do assunto em palavras comuns, fácil de falar)
e `ultimo:` (a última ação conversada e o que falta, numa frase). É isso que aparece na lista de
retomada. Atualize também `atualizado:` com a data de hoje: a lista é ordenada por ela, não pela
data do arquivo. Edição só de forma (cabeçalho, limpeza) não mexe em `atualizado:`. Assunto novo no meio da conversa vai para o ESTADO dele, não para o do kit.
