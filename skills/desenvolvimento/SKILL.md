---
name: desenvolvimento
description: Padrão do time para qualquer mudança de código, mesmo pequena (1 arquivo, 1 botão), e fluxo para entregar funcionalidade ou correção do começo ao fim (analista, devs, qa, revisor-seg, devops). Use ao mudar, corrigir ou acrescentar algo no código: o padrão de 6 passos vale sempre; o fluxo completo, depois do plano aprovado ou quando precisa de mais de uma pessoa do time.
---
# Desenvolvimento pelo time

O gerente (sessão principal) conduz. Cada etapa tem um dono e um critério de saída.

| Etapa | Dono | Sai quando |
|---|---|---|
| 1. Entender | `analista` | regras, critérios de aceite e escopo escritos em `docs/` |
| 2. Desenhar (se precisar) | `arquiteto` | documento curto em `docs/` com a decisão |
| 3. Dividir | gerente | lista de tarefas, cada uma com dono, arquivos e critério |
| 4. Construir | `dev` (carrega a skill `frontend` quando há interface) | teste da tarefa passando |
| 5. Validar | `qa` | veredito APROVADO |
| 6. Segurança (se tocar login, permissão, dado externo, pagamento, servidor) | `revisor-seg` | sem achado crítico ou alto aberto |
| 7. Publicar | `devops` | no ar com prova e backup, só com ok do dono |

## Padrão de mudança (qualquer mudança de código, até a de 1 linha)
1. **Pedido:** copie o pedido do dono, literal, na frente de trabalho (`docs/frentes/<nome>.md`; sem frente, no relato).
2. **Entendimento:** 1 linha: "Vou X em Y; NÃO vou Z". Verbo destrutivo ou pedido dúbio ("remove isso", "renova"): pergunte o alvo exato antes de agir.
3. **Plano:** a lista dos lugares alterados (arquivo e tela ou menu, até 5 linhas). O `git diff --name-only` tem de caber nela.
4. **Versão e aviso:** muda o que o usuário vê ou faz e o projeto tem aviso de versão (ex.: novidades da tela): entrada nova e versão nova. Correção interna: só CHANGELOG. Sem aviso de versão: o motivo em 1 linha.
5. **Teste:** o teste do pedido; Ajuste, só a parte mexida; os demais casos, a suíte completa. O `qa` valida (nunca quem fez).
6. **Relato:** o que mudou, como testar, a versão e o que não conferiu.

**Não fazer além do pedido** vale só na EXECUÇÃO (fazer o que está no plano, de forma cirúrgica). Documentação, aviso de versão, registro no CHANGELOG e no manual e teste fazem parte do pedido (definição de pronto) e não contam como além. Melhoria percebida: 1 linha de "sugestão" no relato, nunca no mesmo diff. Em reunião (planejamento, brainstorm, conselho, revisão crítica) a equipe pode e deve ir além do pedido: sugerir, criticar, pesquisar, achar brechas; nada é alterado e o resultado vira proposta para o dono decidir.

## Quando chamar cada um
**Pergunta única: se der errado, alguém perde dinheiro, dado ou acesso?** Sim ou em dúvida: Risco.

| Caso | Quem faz | Quem confere |
|---|---|---|
| Pergunta, consulta, ideia | gerente responde | ninguém |
| Ajuste: não muda regra, dinheiro, dado, acesso nem servidor | gerente (ou `dev`, se for longo) | `qa`, só a parte mexida, 1 rodada |
| Regra ou tela nova | `analista` escreve a regra, `dev` faz | `qa` completo |
| Risco: dinheiro, dado, login, permissão, entrada externa | `dev` (`analista`, se a regra muda) | `qa` completo **e** `revisor-seg` |
| Servidor ou produção | `devops`, com backup e ok do dono | `qa` antes, se há código; `revisor-seg`; gerente repete a prova depois |

Correção: a segunda rodada confere só o corrigido, com a suíte como prova final. O mesmo ponto falhou duas vezes: não remende, redesenhe ou tire o trecho. Terceira reprovação seguida: leve ao dono.

## Regras
- Ajuste (ver "Quando chamar cada um"): o gerente faz e o `qa` valida. Pule 1, 2 e 3 da tabela, mas siga os 6 passos do padrão de mudança.
- Trabalhe num branch por entrega (`feat/<assunto>` ou `fix/<assunto>`), nunca direto no main. O hook `guarda-fluxo`
  pergunta ao dono antes de commit ou push no main.
- Commits pequenos, mensagem dizendo o que mudou. Ao fim do QA, abra um pull request com o veredito do QA na descrição.
- Publicou: o `devops` cria a tag de versão (`v1.4.0`: o 1º número para mudança que quebra, o 2º para funcionalidade,
  o 3º para correção) e uma linha no `CHANGELOG.md`.
- Devs em paralelo só com arquivos diferentes; no mesmo repositório, use `isolation: "worktree"` no Agent.
- QA reprovou: a falha volta para o mesmo dev com a prova do QA.
- Ninguém sai do escopo da tarefa. Achou outro problema: anote para o gerente, não conserte junto.
- Agente pediu decisão de produto: o gerente leva ao dono com a resposta recomendada.

## Situação em dia
A cada commit, atualize a frente (`docs/frentes/<nome>.md`): o que ficou pronto vai para `## Feito`, tire do
`## Falta`, ajuste `atualizado:`. Documento novo em `docs/`: uma linha em `## Documentos` do `docs/situacao.md`.
O hook `situacao-em-dia` lembra se esquecer. Frente terminada e publicada: `kit concluir <nome>`.

## Fechamento para o dono
Em até 8 linhas: o que foi entregue, prova do QA (comando e resultado), o que ficou fora,
e a próxima ação recomendada (por exemplo "publicar? o devops faz backup e sobe").
