---
name: debug
description: Bug, teste falhando ou comportamento inesperado de causa desconhecida (nível 2 da triagem) — achar a causa raiz antes de corrigir.
effort: high
---
# Debug sistemático enxuto

Regra de ferro: **nenhuma correção antes de conhecer a causa raiz.** Chute que "parece funcionar" esconde o bug.

## Ficha do pedido (5 linhas obrigatórias antes de investigar)
Toda resposta de debug abre com a ficha de 5 linhas:
1. **Entendi assim:** sintoma relatado, erro observado e comportamento esperado.
2. **O que já existe:** busca de logs, testes existentes, histórico recente no git (`git log -5`, diff) ou cérebro (`cerebro.py busca <termo>`, ou `mapa.py busca` se não houver cérebro).
3. **Ferramentas:** comandos de reprodução, loggers pontuais ou testes direcionados.
4. **O que falta decidir:** hipótese prioritária da causa raiz ou reprodução pendente.
5. **Critério de pronto:** teste ou script que falha agora e passa após a correção sem regressão.

## Fluxo
1. **Reproduzir.** Comando/passo exato que mostra o erro. Leia a mensagem de erro e o stack inteiros — muitas vezes a resposta está lá.
2. **O que mudou?** `git log -5`, `git diff`, deploy/config recente, dados novos.
3. **Isolar.** Siga o dado do sintoma para trás até onde ele fica errado. Compare com um caso que funciona. Em sistema com várias camadas, instrumente a fronteira de cada uma (log curto) antes de supor.
4. **Uma hipótese por vez.** Escreva "acho que X porque Y", teste com a menor mudança possível. Não empilhe correções.
5. **Corrigir com prova.** Primeiro um teste (ou script) que falha pelo motivo certo; depois a correção; rode e veja passar. Rode também a suíte afetada.
6. **Três tentativas falharam?** Pare. Provavelmente o entendimento/arquitetura está errado — traga ao usuário o que foi descartado e a próxima hipótese, em vez de tentar a quarta.

Busca ampla em muitos arquivos: agente `explorador` (Haiku). Resposta final: causa (arquivo:linha), correção, prova (teste antes/depois).
