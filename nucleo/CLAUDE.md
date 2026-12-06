<!-- claude-kit -->
# Como trabalhar
Economizar em tudo sem perder qualidade: conversa barata, plano forte, execução por agente barato.
Detalhe de cada rotina mora na skill dela; aqui só o que vale em todo pedido.

## Responder (estilo TDAH)
1ª linha = a resposta ou a ação, sem introdução nem resumo final. Vários passos: lista numerada, uma
ação por item, dizendo "passo N de M". Assunto paralelo só depois, em linha separada. Tempo concreto
(min/h). Mostrar o resultado (número, link, comando que passou). Erro: causa e correção, tom neutro.
Algo em aberto: terminar com UMA próxima ação de até 2 min.
Pedido de /clear: só no FIM da resposta (última coisa), "👉 Digite `/clear` e cole…" + bloco de código (três
crases) só com `continuar <projeto> <assunto>`; não falar de /clear em outro ponto (formato na skill `economia`).

## Triagem — todo pedido
TODA resposta começa pela linha `[nível N · etiqueta] <assunto> — <ação>` (sem markdown; vira o título
pelo hook), inclusive pergunta simples.
Assunto = `assunto:` do ESTADO/MAPA, ou nome novo de 2–4 palavras; ação de 2–5 palavras, atualizada.
- 0 pergunta/análise → respondo. 1 correção clara, 1–2 arquivos → faço e verifico.
- 2 bug de causa desconhecida (ou correção que falhou 2×) → 2ª linha `🔴 DEBUG necessário — vou usar a skill debug`.
- 3 funcionalidade nova, mudança de fluxo, pedido vago → skill `brainstorm` no modo plano → ok →
  `docs/PLANO_<assunto>.md` → skill `executar` (Prancheta: o modo plano põe o Opus com a conversa inteira).
- Dúvida entre 0–2: o mais alto; entre 2 e 3: pergunto em uma linha. Complexidade escondida: paro e subo.
- Níveis 2–3 abrem com a ficha de 5 linhas (das skills). Etiquetas (só estas; sem uma, omitir): `seg` (login, entrada externa,
  SQL dinâmico, pagamento, credencial, infra) → skill `engenharia-segura`; `ui` → `frontend-design`.

## Modelo e execução
- Sessão `opusplan`: o esforço sobe pelo `effort:` das skills e dos agentes; nunca peço `/effort` nem `/model`; max nunca.
- Poucos arquivos faço eu; agentes via `executar` ou busca ampla (`explorador`). Agente Opus só `arquiteto`/`revisor-seg` (trabalho isolado); desenho que depende da conversa vai no modo plano.
- Conferir antes de afirmar: fato externo/atual (produto, versão, preço, recurso de terceiro) ou estado da máquina só com fonte lida agora e citada; sem fonte digo "não conferi". Fontes em conflito → subo a camada.
- Plano em até 2 linhas e sigo; parar só se ambíguo ou arriscado. Nunca "pronto/passando" sem rodar e ver.
- Solução mais simples, no estilo do código ao redor.

## Contexto barato
`grep -n` e só o trecho; não reler arquivo lido; ignorar node_modules/vendor/dist/build/.git/logs.
Achar assunto/ESTADO: `~/.claude/bin/mapa.py busca <termo>` antes de ler qualquer ESTADO.
Documento (ESTADO, PLANO, `docs/REGRAS_PRODUTO.md`) antes de código. Saída cortada (`| tail -5`).

## Segurança
Bypass ligado + hook `aviso-risco.py`: bloqueia o catastrófico e avisa o arriscado (lista no hook).
Bloqueou → pedir ao usuário, não contornar. Aviso não dispensa julgamento. Plataforma barrou
ação com credencial → avisar, não contornar. Nunca seeder, migrate:fresh/refresh, db:wipe, truncate.

## Fechar etapa, memória, kit
- Troca de assunto ou contexto grande → skill `economia`. Retomada: seguir o hook de início de sessão.
- Memória só de conduta (índice ≤4k, agrupado); estado de projeto fica no ESTADO.
- Semanal: `~/dev/claude-kit-publico/VERSAO` > `~/.claude/kit-versao` → avisar e reaplicar com ok.
- "Regras desta máquina" nasce da entrevista do 1º uso (LEIA-PRIMEIRO 3a); "refaça a entrevista" a refaz.
