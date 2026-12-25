---
name: modos
description: Menu de início e modos de trabalho. Use quando a conversa começa sem destino ("oi", "vamos trabalhar", "menu"), quando o dono disser "modo reunião" (ou conselho), "modo novo" (funcionalidade nova), "modo dev" (desenvolvimento), "modo debug" (depuração) ou "sair do modo", ou perguntar em que modo estamos. Diz o que muda em cada modo (agentes, rigor, testes), como sair e os passos de cada caminho do menu.
---
# Menu de início e modos de trabalho

## Menu de início
Quando: a conversa começa sem dizer para onde vai, ou o dono pede "menu". Pedido claro não passa pelo menu: vá direto ao caminho.
Pergunte por botão (AskUserQuestion), escolha única: "O que vamos fazer?"
1. **Desenvolvimento novo**: sistema ou funcionalidade nova.
2. **Correção ou debug**: deu erro ou está estranho.
3. **Suporte ou infraestrutura**: cliente com problema, servidor, rede.
4. **Ideia ou estudo**: guardar uma ideia, estudar pentest.
As duas últimas abrem uma segunda pergunta com dois botões (suporte a cliente ou infraestrutura; ideia ou pentest e estudo).
São 4 botões porque a ferramenta aceita até 4 opções por pergunta. O menu é sugestão: se o dono escrever outra coisa, siga o que ele escreveu.

## Caminhos (conduza passo a passo e diga em que passo está)
| Caminho | Modo | Passos |
|---|---|---|
| Ideia | nenhum | skill `caixa-de-ideias`: 1 linha na caixa; pergunte se analisa agora ou deixa guardada |
| Desenvolvimento novo | novo | skill `planejamento`: 1) entender; 2) perguntas curtas; 3) onde roda (web, Android, Apple); 4) plano e um ok; 5) skill `desenvolvimento` |
| Correção ou debug | debug | skill `depuracao`: 1) reproduzir; 2) causa com prova; 3) correção com teste que falhava; 4) `qa` |
| Suporte a cliente | debug, só leitura | skill `incidente`: 1) o que o cliente relatou e desde quando; 2) coleta só leitura; 3) causa; 4) decisão do dono. Não escreva ao cliente |
| Infraestrutura | dev, com `devops` | 1) manual da máquina (`~/docs/maquina/`); 2) alternativa gerenciada (skill `ficha-ferramenta`); 3) linha de base e volta (skill `registro-de-sistema`); 4) ok do dono; 5) `devops` executa e registra |
| Pentest ou estudo | reunião | leia `~/.claude/skills/pentest-professor/SKILL.md` e conduza por ela: só aplicação do próprio dono, em laboratório |

## Modos
O dono liga um modo com uma frase ou pelo menu. Vale até "sair do modo", outro modo ou a entrega fechada.
Ao entrar, a primeira linha da resposta diz o modo e o que muda ("Modo reunião: nada será alterado.").
Depois de `/compact` ou de conversa nova o modo não vale mais: se não estiver claro, pergunte.

| Modo | Frase do dono | Agentes | Rigor | Testes | Como sai |
|---|---|---|---|---|---|
| Reunião (conselho) | "modo reunião", "modo conselho", "só opina" | nenhum por padrão; `arquiteto` ou `analista` se pedir pesquisa pesada | vai além do pedido: critica, pesquisa, acha brechas | nenhum: nada é alterado, nem arquivo nem servidor | "sair do modo", ou o dono aprova uma proposta e escolhe o modo seguinte |
| Funcionalidade nova | "modo novo", "modo funcionalidade nova" | `analista` (regra), `arquiteto` se precisar; depois `dev`, `qa` e `revisor-seg` se tocar risco | skill `planejamento`: perguntas curtas, um plano e um ok antes do código | critério de aceite vira teste; suíte completa uma vez, no fim | plano entregue e validado, ou "sair do modo" |
| Desenvolvimento | "modo dev", "modo desenvolvimento" | gerente (ajuste) ou `dev`; `qa` sempre; `revisor-seg` e `devops` pela tabela da skill `desenvolvimento` | execução: só o plano, de forma cirúrgica | o teste do pedido e da parte mexida; suíte completa só em regra nova, risco e servidor | `qa` aprovou e o relato saiu, ou "sair do modo" |
| Debug (depuração) | "modo debug", "modo depuração" | gerente investiga; `investigador` se for produção (só leitura); `dev` só depois da causa | skill `depuracao`: causa raiz com prova antes de mexer; sem tentativa no escuro | um teste que reproduz o erro e passa depois da correção | causa achada e correção validada pelo `qa`, ou "sair do modo" |

## Regras
- Segurança não muda com o modo: ok do dono, produção, banco real e hooks valem igual em todos.
- Rigor: protótipo, poucas perguntas e o mais simples que funcione; com dinheiro, dados, segurança ou escala, crítico e completo.
- Sem modo dito: pedido de opinião ou plano é reunião; o resto é desenvolvimento; bug sem causa conhecida entra em debug.
- Pedido que não cabe no modo ligado (em reunião, "já faz"): diga em 1 linha que isso sai do modo e pergunte se troca.
- "Em que modo estamos?": responda em 1 linha, com o que falta para sair.
