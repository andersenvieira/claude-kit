# Modelo e esforço por tarefa

Para o gerente, ao chamar um agente. O padrão de cada agente está no cabeçalho dele (`agents/<nome>.md`); troque na chamada só com motivo.
Fonte: documentação oficial do Claude Code, lida em 25/12/2026: https://code.claude.com/docs/en/model-config (apelidos de modelo e
níveis de esforço) e https://code.claude.com/docs/en/sub-agents (campos `model` e `effort` do agente). Os apelidos passam a apontar
para versões novas com o tempo: reconfira a cada versão do kit.

## Qual modelo
| Apelido | O que a documentação diz | No kit |
|---|---|---|
| `fable` | para as tarefas mais difíceis e mais longas ("hardest and longest-running tasks") | quem decide: `analista`, `arquiteto`, `revisor-seg`, `fiscal`. Erro aqui custa caro e aparece tarde |
| `opus` | ponto de partida recomendado para programar e para trabalho complexo em vários passos | quem faz e confere: `dev`, `qa`, `devops`, `investigador` |
| `sonnet` | para tarefas mais leves e bem delimitadas ("lighter, well-scoped tasks") | só a pedido do dono, em tarefa pequena (um arquivo, critério claro). Em tarefa grande bateu o limite de turnos (medido em 25/12/2026) |
| `haiku` | rápido e eficiente, para tarefas simples | busca e leitura simples; não decide, não programa, não investiga incidente |

Regra de bolso: quem decide regra, desenho ou segurança usa `fable`; quem executa e confere usa `opus`; os menores, só em tarefa
pequena e a pedido do dono. Trocar o padrão de um agente é decisão do dono (há teste que segura).

Ordem que o Claude Code usa (página sub-agents): o modelo passado na chamada do agente, depois o `model` do cabeçalho, depois a
variável `CLAUDE_CODE_SUBAGENT_MODEL`, depois o modelo da conversa. Ou seja: o cabeçalho do kit vale mais que essa variável, mas
perde para o modelo passado na chamada, e `CLAUDE_CODE_SUBAGENT_MODEL_FORCE=1` ignora os dois. Não defina essa segunda variável.

## Qual esforço
A documentação lista `low`, `medium`, `high`, `xhigh` e `max` e avisa que a escala é calibrada por modelo. Agente em modelo diferente
do da conversa não herda o esforço da sessão: por isso todo agente do kit declara o seu.

| Esforço | Quando (documentação) | No kit |
|---|---|---|
| `low` | troca rápida que você confere em seguida, rascunho, mudança pequena como renomear | consulta simples |
| `medium` | trabalho do dia a dia com escopo claro | `investigador` (coleta por lista) |
| `high` | quando a verificação importa ou há caso de borda | padrão dos outros agentes |
| `xhigh` | raciocínio mais fundo, com mais gasto | só com ganho medido |
| `max` | problema difícil sem ninguém olhando, como achar falha de segurança; pode render pouco a mais e pensar demais | revisão de segurança de dinheiro ou acesso, a pedido do dono |

## Tarefa grande
Todo agente tem limite de turnos (`maxTurns` no cabeçalho). Ao bater o limite, a saída volta marcada como parcial e o agente pode
ser retomado (página sub-agents). Para não perder trabalho:
1. Divida antes de chamar: cada parte com entrega própria (um critério de aceite, poucos arquivos), que cabe em uma rodada.
2. Peça relatório parcial: "ao fechar cada parte, faça commit no branch e diga o que ficou pronto, o que falta e o próximo passo".
3. Agente parou no meio: continue o mesmo agente, que guarda o contexto, em vez de começar outro do zero.
4. Dois ou mais agentes ao mesmo tempo: arquivos diferentes, e o `fiscal` confere (skill `desenvolvimento`).
