---
name: desenvolvimento
description: Fluxo do time para desenvolver e entregar uma funcionalidade ou correção do começo ao fim (analista, devs, qa, revisor-seg, devops). Use depois do plano aprovado, ou quando o pedido precisa de mais de uma pessoa do time ou mexe em mais de 2 arquivos.
---
# Desenvolvimento pelo time

O gerente (sessão principal) conduz. Cada etapa tem um dono e um critério de saída.

| Etapa | Dono | Sai quando |
|---|---|---|
| 1. Entender | `analista` | regras, critérios de aceite e escopo escritos em `docs/` |
| 2. Desenhar (se precisar) | `arquiteto` | documento curto em `docs/` com a decisão |
| 3. Dividir | gerente | lista de tarefas, cada uma com dono, arquivos e critério |
| 4. Construir | `dev-front` / `dev-back` | teste da tarefa passando |
| 5. Validar | `qa` | veredito APROVADO |
| 6. Segurança (se tocar login, permissão, dado externo, pagamento, servidor) | `revisor-seg` | sem achado crítico ou alto aberto |
| 7. Publicar | `devops` | no ar com prova e backup, só com ok do dono |

## Regras
- Pedido pequeno e claro (até 2 arquivos, sem regra nova): o gerente faz e o `qa` valida. Pule 1, 2 e 3.
- Trabalhe num branch por entrega (`feat/<assunto>` ou `fix/<assunto>`), nunca direto no main. O hook `guarda-fluxo`
  barra commit e push no main.
- Commits pequenos, mensagem dizendo o que mudou. Ao fim do QA, abra um pull request com o veredito do QA na descrição.
- Publicou: o `devops` cria a tag de versão (`v1.4.0`: o 1º número para mudança que quebra, o 2º para funcionalidade,
  o 3º para correção) e uma linha no `CHANGELOG.md`.
- Devs em paralelo só com arquivos diferentes; no mesmo repositório, use `isolation: "worktree"` no Agent.
- QA reprovou: a falha volta para o mesmo dev com a prova do QA. Três reprovações seguidas: pare e leve ao dono.
- Ninguém sai do escopo da tarefa. Achou outro problema: anote para o gerente, não conserte junto.
- Agente pediu decisão de produto: o gerente leva ao dono com a resposta recomendada.

## Situação em dia
A cada commit, atualize a frente (`docs/frentes/<nome>.md`): o que ficou pronto vai para `## Feito`, tire do
`## Falta`, ajuste `atualizado:`. Documento novo em `docs/`: uma linha em `## Documentos` do `docs/situacao.md`.
O hook `situacao-em-dia` lembra se esquecer. Frente terminada e publicada: `kit concluir <nome>`.

## Fechamento para o dono
Em até 8 linhas: o que foi entregue, prova do QA (comando e resultado), o que ficou fora,
e a próxima ação recomendada (por exemplo "publicar? o devops faz backup e sobe").
