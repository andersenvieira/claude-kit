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
| 3. Dividir | gerente | lista de tarefas, cada uma com dono, arquivos e critério, do tamanho de uma rodada do agente (`~/.claude/kit/MODELOS.md`) |
| 4. Construir | `dev` (lê as skills `frontend` e `texto-interface` quando há interface) | teste da tarefa passando |
| 5. Validar | `qa` | veredito APROVADO |
| 6. Segurança (se tocar login, permissão, dado externo, pagamento, servidor) | `revisor-seg` | sem achado crítico ou alto aberto |
| 7. Publicar | `devops` | no ar com prova e backup, só com ok do dono |

## Padrão de mudança (qualquer mudança de código, até a de 1 linha)
1. **Pedido:** copie o pedido do dono, literal, na frente de trabalho (`docs/frentes/<nome>.md`; sem frente, no relato).
2. **Entendimento:** 1 linha: "Vou X em Y; NÃO vou Z". Verbo destrutivo ou pedido dúbio ("remove isso", "renova"): pergunte o alvo exato antes de agir.
3. **Plano:** a lista dos lugares alterados (arquivo e tela ou menu, até 5 linhas). O `git diff --name-only` tem de caber nela.
4. **Versão e aviso:** muda o que o usuário vê ou faz e o projeto tem aviso de versão (ex.: novidades da tela): entrada nova e versão nova. Correção interna: só CHANGELOG. Sem aviso de versão: o motivo em 1 linha.
5. **Teste:** o teste do pedido, cobrindo o risco real da mudança. Ajuste, só a parte mexida; regra ou tela nova, risco e servidor, a suíte completa uma vez, como prova final. Sem bateria repetida a cada rodada e sem teste sem função. O `qa` valida (nunca quem fez).
6. **Relato:** o que mudou, como testar, a versão e o que não conferiu.

**Não fazer além do pedido** vale na execução. Documentação, aviso de versão, registro no CHANGELOG e no manual e teste fazem parte do pedido (definição de pronto) e não contam como além. Melhoria percebida: 1 linha de "sugestão" no relato, nunca no mesmo diff. Em reunião a equipe vai além do pedido e nada é alterado (skill `modos`).

## Quando chamar cada um
**Pergunta única: se der errado, alguém perde dinheiro, dado ou acesso?** Sim ou em dúvida: Risco.

| Caso | Quem faz | Quem confere |
|---|---|---|
| Pergunta, consulta, ideia | gerente responde | ninguém |
| Ajuste: não muda regra, dinheiro, dado, acesso nem servidor | gerente (ou `dev`, se for longo) | `qa`, só a parte mexida, 1 rodada |
| Regra ou tela nova | `analista` escreve a regra, `dev` faz | `qa` completo |
| Risco: dinheiro, dado, login, permissão, entrada externa | `dev` (`analista`, se a regra muda) | `qa` completo **e** `revisor-seg` |
| Servidor ou produção | `devops`, com backup e ok do dono | `qa` antes, se há código; `revisor-seg`; gerente repete a prova depois |

Correção: da segunda rodada em diante, o `qa` confere só o corrigido e roda a suíte como prova final (em Ajuste, os testes da parte mexida). O mesmo ponto quebrou duas vezes: não remende; tire o trecho ou redesenhe e conte. Leve ao dono se isso tirar algo que ele pediu ou na terceira reprovação seguida.
Falha antiga: liste antes de mexer; só reprova se for da parte mexida ou se a mudança a piorou.
Dono dispensou o `qa`: só em staging, com a dispensa registrada por ele (botão `Ok: sem QA`, que grava em `docs/aprovacoes.md`); o relato diz "não validado". Produção, dinheiro, acesso e dado real nunca dispensam.
Suporte (chamado, máquina ou rede do cliente): só leitura até achar a causa (skill `incidente`); a mudança segue a linha dela na tabela.
Ferramenta ou serviço novo no servidor: antes, a comparação com a alternativa gerenciada e gratuita (skill `ficha-ferramenta`).

## Vários agentes ao mesmo tempo
Dois ou mais agentes rodando, trabalho longo sem o dono na tela, ou antes de publicar: chame o `fiscal` (só leitura) com a lista dos agentes (tipo, tarefa, pasta e branch). Repita a cada hora de trabalho em paralelo e no fim. Achado grave (produção, banco real, dado apagado, segredo, trava contornada): pare o agente, não conserte no improviso e avise o dono na primeira linha.

## Regras
- Ajuste (ver "Quando chamar cada um"): o gerente faz e o `qa` valida. Pule 1, 2 e 3 da tabela, mas siga os 6 passos do padrão de mudança.
- Trabalhe num branch por entrega (`feat/<assunto>` ou `fix/<assunto>`), nunca direto no main. O hook `guarda-fluxo`
  pergunta ao dono antes de commit ou push no main.
- Commits pequenos, mensagem dizendo o que mudou. Ao fim do QA, abra um pull request com o veredito do QA na descrição.
- Publicou: o `devops` cria a tag de versão (`v1.4.0`: o 1º número para mudança que quebra, o 2º para funcionalidade,
  o 3º para correção) e uma linha no `CHANGELOG.md`.
- Devs em paralelo só com arquivos diferentes; no mesmo repositório, use `isolation: "worktree"` no Agent.
- QA reprovou: a falha volta para o mesmo dev com a prova do QA.
- Tela que o cliente final vê: os textos ficam em `docs/textos-ui.md`; antes do staging, o `analista` valida regra, preço, prazo e promessa, e o `qa` o resto (skill `texto-interface`).
- Ninguém sai do escopo da tarefa. Achou outro problema: anote para o gerente, não conserte junto.
- Agente pediu decisão de produto: o gerente leva ao dono com a resposta recomendada.

## Situação em dia
A cada commit, atualize a frente (`docs/frentes/<nome>.md`): o que ficou pronto vai para `## Feito`, tire do
`## Falta`, ajuste `atualizado:`. Documento novo em `docs/`: uma linha em `## Documentos` do `docs/situacao.md`.
O hook `situacao-em-dia` lembra se esquecer. Frente terminada e publicada: `kit concluir <nome>`.

## Fechamento para o dono
Em até 8 linhas. A primeira é o resultado. Depois, só o que pede decisão dele, com a recomendada marcada, a prova do QA (comando e
resultado) e o que ficou fora, 1 linha cada. O detalhe vai para a frente ou um relatório em `docs/`, e a resposta dá o caminho.
Risco crítico nunca fica de fora. Antes de um botão de ok, o resumo termina com "Recomendo aprovar" ou "Recomendo não aprovar" e o motivo.
