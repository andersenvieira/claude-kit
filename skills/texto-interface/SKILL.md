---
name: texto-interface
description: Escrever e conferir o texto que o usuário lê na tela (rótulo, botão, erro, aviso, vazio) em português natural e curto, sem instrução de como o sistema funciona e sem promessa que ninguém mediu. Use em toda tarefa que cria ou muda texto de interface; o dev entrega a lista de textos, o analista valida antes de ir ao ar e o qa confere com o grep de proibidos.txt.
---
# Texto de interface

O texto da tela é parte do produto. Quem usa lê no celular, com pressa, e não quer manual.
Esta skill vale junto com a `frontend` (o visual).

## Teste do banco (antes de entregar cada texto)
Pergunta: "o aplicativo do Nubank ou do Inter mostraria exatamente este texto?" Se não, reescreva.
Português institucional: frase curta, palavra consagrada, sem gíria, sem fala de corredor e sem tradução ao pé da letra.
Vale para tela, e-mail, painel interno e página feita para o dono. Guia e exemplos: o guia de textos da máquina, se existir.

| Conversa de equipe (reprova) | Texto de produto |
|---|---|
| Fazendo agora, Rodando | Em andamento |
| Terminou há pouco, Pronto | Concluída, Últimas 24 horas |
| Parado, Sem sinal | Sem atualização |
| Esperando você | Aguardando sua aprovação |
| Último sinal | Última atividade |
| Rodando comando | Execução de comando |
| Deu erro, Não salvou | O fato: "Este CPF já está cadastrado." |

## Regras
1. **Rótulo é um substantivo curto**: "Início", "Término", "Duração", "Valor", "Quadra", "Nome de exibição no painel".
   Nunca uma frase nem um verbo no lugar do substantivo ("termina", "começa" não são rótulo).
2. **Botão é um verbo de ação só**, no infinitivo, igual em todo o fluxo: "Reservar", "Pagar", "Cancelar", "Salvar".
   Se a tela diz "Reservar", a confirmação não diz "Agendar" nem "Confirmar horário". Escolha um e repita.
3. **Termo exato, um por coisa.** Use o mesmo nome em tela, e-mail, erro e documentação. Se o dono definiu
   "Duração", não existe "Tempo de jogo" nem "Total de horas".
4. **Horário**: `13:00 → 14:00` (24 h, dois pontos, seta com espaço). Data: `31/12/2026`. Dinheiro: `R$ 1.234,56`.
5. **Erro**: uma frase que diz o que aconteceu e como resolver. "Este horário já foi reservado. Escolha outro."
   Sem código técnico, sem "ocorreu um erro", sem culpar o usuário.
6. **Vazio**: o que falta e a ação. "Nenhuma reserva ainda." + botão "Reservar".
7. **Confirmação**: diz o que foi feito, com o dado. "Reserva confirmada: Quadra 2, 13:00 → 14:00."

## Proibido
- **Instrução de como o sistema funciona**: "Ao clicar aqui…", "O sistema irá…", "Toque no botão abaixo para…". A tela se explica pelo rótulo; se precisa de manual, o desenho está errado.
- **Promessa que ninguém mediu**: tempo ("em menos de 2 minutos", "rápido", "instantâneo"), número, garantia, "seguro", "100%".
  Só escreva um número se ele vem do sistema (dado real) ou do dono (regra de negócio escrita).
- **Diminutivo** ("rapidinho", "pouquinho", "botãozinho") e **ponto de exclamação**.
- **Texto pequeno explicando o que o rótulo já diz** (`<small>`, legenda cinza embaixo do campo). Se o rótulo basta, apague a legenda.
- Ponto médio (·) e seta (→) de enfeite; a seta só entre horários.
- "Por favor", "Ops", "Uau", "Eita", emoji.

## Vocabulário de referência (não copie frases; use as palavras)
Apps de reserva conhecidos (Playtomic para esporte, Airbnb para hospedagem, Booking para viagem) já treinaram o usuário nestas palavras:

| Em vez de | Use |
|---|---|
| Marcar, Agendar horário, Fazer reserva | Reservar |
| Ver o que tem livre | Horários disponíveis |
| Preço, Custo, Total a pagar | Valor (e Total, quando soma itens) |
| Começo, Hora inicial | Início |
| Fim, Hora final | Término |
| Tempo de jogo, Duração total | Duração |
| Jogos em aberto, Rachas | Partidas abertas |
| Entrar no jogo | Entrar na partida |
| Desmarcar, Desistir | Cancelar reserva |
| Procurar | Buscar |
| Informações, Mais info | Detalhes |
| Quem vai jogar | Jogadores |
| Nome que aparece | Nome de exibição no painel |
Cancelamento, reembolso e prazo são regras do projeto: escreva o que o `docs/requisitos.md` diz, nunca o que "costuma ser".

## Lista de textos do projeto: `docs/textos-ui.md`
Um arquivo por projeto, com **todos** os textos públicos (o que o cliente final vê), uma linha por texto:
```
| Onde | Tipo | Texto |
|---|---|---|
| Reservas > lista | Rótulo | Início |
| Reservas > lista | Botão | Reservar |
| Reservas > erro de conflito | Erro | Este horário já foi reservado. Escolha outro. |
```
- O `dev` cria ou atualiza as linhas da tela que mexeu e entrega a lista junto com o código. Texto novo na tela que não está na lista = falha.
- Antes do staging, o `analista` valida na lista só regra, preço, prazo e promessa (nenhum número inventado); termo exato, botão único por ação e nada proibido são do `qa`.
- Mudou um termo: troque em todas as telas, e-mails e na lista, num só passo.

## Conferir (qa e dev)
```
LC_ALL=C.UTF-8 grep -rniEf ~/.claude/skills/texto-interface/proibidos.txt <arquivos de tela ou pasta de views>
```
Cada linha achada é falha até se provar que está certa (por exemplo, "garantia" numa regra escrita do dono). Sem achado
não é aprovação: o grep só pega o óbvio. Leia também a lista de textos e procure termo trocado, promessa sem fonte
e instrução disfarçada. Na captura (`kit shot`), confira se nenhum texto importante termina em "…".
