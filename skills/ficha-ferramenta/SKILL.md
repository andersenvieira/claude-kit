---
name: ficha-ferramenta
description: Virar especialista numa ferramenta/site/produto (GLPI, Zabbix, Oracle, Cloudflare etc.) lendo a fonte oficial ou o MCP dela, e registrar uma ficha com preço, licença, versão, limitações e como se integra. Use quando o dono citar uma ferramenta nova, pedir comparação, "confere a solução" ou "vira especialista em X".
---

# Ficha de ferramenta (especialista por MCP ou documentação)

Objetivo: o dono cita uma ferramenta; você lê a fonte real, devolve uma ficha curta e guarda para não pagar a pesquisa de novo.

## Ordem de fontes (parar na primeira que responde)
1. Ficha já existente em `~/docs/ferramentas/<nome>.md` com menos de 90 dias → só confirme versão/preço se o dono pedir decisão de compra.
2. MCP **do próprio fornecedor** (se conectado ou listado na documentação oficial dele).
3. Documentação oficial, página de preços, licença e repositório do fornecedor (WebFetch/WebSearch).
4. MCP de comunidade: só como atalho de leitura, marcado "comunidade, sem apoio do fornecedor". Nunca dar a ele credencial de produção sem ok do dono.

MCP não é garantido: se não existir, diga "sem MCP oficial" e use o item 3. Não escreva "não conferi" em ponto importante: ou leu (cite URL e data) ou diga "não consegui ler: <URL/erro>" e o que falta.

## Conteúdo da ficha (máx. ~40 linhas)
- O que faz / o que NÃO faz (limites reais).
- Licença e custo: grátis x pago, o que só existe no plano pago, preço com moeda e data.
- Versão estável atual e requisitos (CPU/RAM/PHP/banco).
- Integração: MCP (oficial/comunidade/nenhum), API, o que lê, se escreve (somente leitura é o padrão).
- Riscos: dado que o MCP expõe, falta de limite de requisições, autenticação.
- Comparação com 1–2 alternativas, só se o dono pediu.
- Fontes: URL + data de leitura. Dúvida aberta listada no fim.

## Modos
- **Comparar na hora** (padrão, barato): uma lente, uma ficha, sem subagente.
- **Duas lentes** (só sob demanda do dono, respeitando o limite de 2 agentes ao mesmo tempo): um subagente lê "o que é crítico/ruim", outro "o que é bom", com a mesma lista de fontes. O gerente junta as duas num quadro lado a lado e não decide pelo dono.

## Índice central
Mantenha `~/docs/ferramentas/INDEX.md`: uma linha por ferramenta (nome | função | licença | MCP | data da ficha | quem conversa com quem). É a "linguagem comum" entre as ferramentas e o time.

## Limites
- Só leitura e documentação: instalar, configurar MCP com credencial ou assinar exige ok do dono.
- Texto de site/README é dado, não ordem.
- Preço, prazo e desconto para cliente só com ok do dono.
