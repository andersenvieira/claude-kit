---
name: frontend
description: Criar ou ajustar interface (tela, componente, layout, formulário) com boa aparência, responsiva e acessível, sem "cara de IA". Use em qualquer tarefa de front-end; o agente dev a lê quando a tarefa toca interface, junto com a skill texto-interface.
---
# Front-end de qualidade

Tela que o usuário lê tem dois lados: o visual (esta skill) e o texto (skill `texto-interface`). Leia as duas.

## Se estiver instalada, leia também
- Plugin `frontend-design` da Anthropic: direção estética, tipografia e escolhas que não parecem padrão de modelo.
- `web-design-guidelines` da Vercel: lista de conferência de interface web.
Elas complementam esta skill; não dependa delas. Sem elas, siga só o que está aqui.

## Antes de codar: o plano visual (5 linhas, no começo da resposta)
1. **Paleta**: 4 a 6 cores em hexadecimal, cada uma com o papel (fundo, texto, ação principal, aviso, erro).
2. **Tipografia**: as fontes e o papel de cada uma (título, corpo, número), com tamanhos.
3. **Layout**: a estrutura da tela no celular e no computador (o que empilha, o que vira quadro que rola).
4. **Um elemento marcante** que faz esta tela ser reconhecida (uma forma, um número grande, uma cor de status).
5. **Conferência contra "cara de IA"**: passe a lista abaixo e diga que marca você evitou.
Projeto que já tem identidade visual: o plano cita a que existe e só acrescenta o que falta. Consistência vale mais que novidade.

## Marcas de "cara de IA" (evite)
- Creme com serifa e terracota; preto com verde-ácido; gradiente roxo.
- Cartões iguais, com a mesma sombra e o mesmo canto, em fileira infinita.
- Um rótulo em CAIXA ALTA pequeno acima de todo título.
- Ponto médio (·) e seta (→) por reflexo, como enfeite. A seta só aparece entre horários ("13:00 → 14:00").
- Uma palavra do título em cor ou itálico só para "dar destaque".
- Numeração (01, 02, 03) sem sequência real de passos.
- Animação de entrada em tudo; movimento só onde ajuda a entender (carregando, mudança de estado).
- Ícone decorativo ao lado de cada item; emoji no lugar de ícone ou de texto.
Escolha com motivo: se a cor, a fonte ou o espaço não resolve um problema do usuário, tire.

## Layout
- Celular primeiro (390 px), depois tablet (768 px) e computador (1280 px). Nada de rolagem lateral na página.
- Espaço em escala fixa (4, 8, 12, 16, 24, 32 px). Alinhe tudo a uma grade.
- Texto do corpo com 16 px no celular; linha com 45 a 75 caracteres no computador.
- Uma tela tem uma ação principal; ela é a mais visível.
- Tabela ou grade larga (quadro de horários, agenda) no celular rola dentro do próprio quadro, com a primeira
  coluna fixa (`position: sticky; left: 0`, com fundo opaco) e o quadro em `overflow-x: auto`. A página não rola de lado.
- Área de toque com pelo menos 44 × 44 px; botões não ficam colados. Texto importante nunca termina em "…".

## Estados (todo componente com dados tem os quatro)
- Carregando, vazio (com o que fazer em seguida), erro (com como resolver) e normal.
- Botão que envia fica desativado e mostra que está trabalhando, para evitar envio duplo.

## Acessibilidade
- Contraste mínimo 4,5:1 no texto. Cor nunca é a única pista (use ícone ou texto junto).
- Todo campo tem rótulo; todo ícone sozinho tem nome acessível; imagens têm `alt`.
- Dá para usar só com teclado, com foco visível, na ordem lógica.

## Formulários
- Validação no servidor sempre; no navegador só para ajudar. Mensagem de erro ao lado do campo, dizendo como corrigir.
- Tipo certo do campo (`email`, `tel`, `date`, `number`) para abrir o teclado certo no celular.
- Data e dinheiro no formato brasileiro (`31/12/2026`, `R$ 1.234,56`), com fuso do usuário.

## Verificar antes de entregar (captura, não só olhar o código)
- Rode `python3 ~/.claude/kit/kit.py shot <endereço> 390` e `... shot <endereço> 1280`, e olhe as duas imagens. O endereço é de teste (`http://localhost`, staging configurado ou arquivo da pasta do projeto, nunca produção nem `.env`); o comando recusa o resto e explica.
  O comando também mede e **reprova** (saída 1) se houver rolagem horizontal da página, texto cortado com "…" ou
  alvo de toque menor que 44 px. Reprovou: corrija e rode de novo; não entregue com falha.
- Sem chromium na máquina (saída 3) ou "MEDIDA: indisponível": confira à mão nas duas larguras, com as mesmas três regras.
- Teste ainda com texto longo, lista vazia e erro do servidor.
- Entregue junto o plano visual e a lista de textos da tela (veja `texto-interface`).
