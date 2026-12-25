---
name: caixa-de-ideias
description: Caixa de ideias do dono (a "caixinha") - guardar ideia nova sem parar o trabalho e analisar a caixa quando ele pedir ("analisa a caixinha", "o que tem na caixa", "tria as ideias"). Diz quem grava, quem analisa, o veredito de cada ideia e como ela sai da caixa.
---
# Caixa de ideias

Arquivo: `~/docs/ideias/CAIXA.md`, uma ideia por linha. Serve para a ideia não se perder e não interromper o trabalho.

## Guardar (a qualquer hora)
- Linha: `- [segmento] ideia em uma frase (data, de quem)`. Os segmentos são os do cabeçalho da caixa (um por negócio ou máquina).
  Dado de um segmento nunca vai para outro.
- Quem grava é o gerente. Subagente devolve a ideia no relato; não grava.
- Guardou: avise em 1 linha e siga o que estava fazendo. Ideia repetida: junte à linha que já existe.
- Ideia não é pedido: nada é implementado direto da caixa.

## Analisar (sob demanda, sem esperar a semana)
Quando: o dono pedir; ao guardar, se ele disser "já analisa"; ou ao fechar uma entrega com a caixa acima de 12 KB (ofereça por
botão: "Analisar agora" ou "Deixar na caixa").
1. Leia só o pedido: um segmento, as novas ou todas.
2. Cada ideia recebe um veredito, com o motivo em 1 linha:
   - **Pode**: resolve um problema que já aconteceu (diga onde foi medido), cabe no que existe e tem próxima ação clara.
   - **Ajuste**: a ideia serve, mas de outro jeito (menor, com o que já existe, com serviço gerenciado, depois de outra). Diga o ajuste.
   - **Não pode**: sem problema medido, repete o que existe, aumenta o que o servidor tem de manter sem ganho ou fere a segurança.
   Hipótese sem medida não vira projeto: vira "medir primeiro", com o que medir.
3. Mudança no próprio kit só entra com problema medido, tirando algo equivalente e depois de 2 semanas de teste.
4. Pesquisa pesada (comparar ferramentas, preço, API): `arquiteto`, com fonte oficial. Regra de negócio, escopo e horas: `analista`.
5. Grave a análise em `~/docs/ideias/TRIAGEM-AAAA-MM-DD.md`. Responda em até 8 linhas: quantas de cada veredito e só as que pedem
   decisão do dono, com a recomendada marcada.

## Sair da caixa (só com a decisão do dono)
- Aprovada: vira frente e plano (skill `planejamento`). A linha sai da caixa e vai para `~/docs/ideias/ARQUIVO.md`, com o caminho do plano.
- Recusada: vai para `~/docs/ideias/ARQUIVO.md`, com a data e o motivo em 1 linha. Nada é apagado.
- Sem decisão: fica na caixa, com o veredito e a data no fim da linha. Não se analisa de novo sem fato novo.

## Papéis
| Quem | O que faz |
|---|---|
| Dono | traz a ideia e decide o que sai da caixa |
| Gerente | guarda, chama a análise e mostra o resultado |
| `analista` | veredito de regra, escopo e horas |
| `arquiteto` | pesquisa e comparação, com fonte |
| Demais agentes | devolvem a ideia ao gerente; não gravam na caixa |
