---
name: modos
description: Modos de trabalho que o dono liga com uma frase - "modo reunião" (ou conselho), "modo novo" (funcionalidade nova), "modo dev" (desenvolvimento), "modo debug" (depuração) - e desliga com "sair do modo". Use quando o dono disser uma dessas frases ou perguntar em que modo estamos. Diz o que muda em cada um (agentes, rigor, testes) e como sair.
---
# Modos de trabalho

O dono liga um modo com uma frase. Ele vale até "sair do modo", outro modo ou a entrega fechada.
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
- Sem modo dito: pedido de opinião ou plano é reunião; o resto é desenvolvimento; bug sem causa conhecida entra em debug.
- Pedido que não cabe no modo ligado (em reunião, "já faz"): diga em 1 linha que isso sai do modo e pergunte se troca.
- "Em que modo estamos?": responda em 1 linha, com o que falta para sair.
