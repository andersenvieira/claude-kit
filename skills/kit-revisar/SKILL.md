---
name: kit-revisar
description: Revisa as mudanças de um projeto (diff e testes) e dá o veredito do qa. Só leitura.
disable-model-invocation: true
argument-hint: [projeto]
---
Só leitura: não grave nem altere arquivo, memória ou configuração; não corrija nada.
Projeto de $ARGUMENTS, em `~/dev/<projeto>`: rode `git status --short`, `git diff --stat` e a suíte de testes do projeto (só rodar e mostrar a saída curta).
Chame o agente `qa` com esse diff: veredito APROVADO ou REPROVADO, com a prova. Tela mudada sem aviso de versão nem motivo = REPROVADO.
Sem projeto, pergunte qual. Termine com a próxima ação recomendada.
