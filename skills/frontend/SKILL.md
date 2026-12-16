---
name: frontend
description: Criar ou ajustar interface (tela, componente, layout, formulário) com boa aparência, responsiva e acessível. Use em qualquer tarefa de front-end; o agente dev a lê quando a tarefa toca interface.
---
# Front-end de qualidade

## Antes de desenhar
- Use o que o projeto já tem: componentes, cores, espaçamentos, fonte. Consistência vale mais que novidade.
- Uma tela tem uma ação principal. Ela é a mais visível; o resto fica mais discreto.

## Layout
- Celular primeiro (360 px), depois tablet (768 px) e desktop (1280 px). Nada de rolagem lateral.
- Espaço em escala fixa (4, 8, 12, 16, 24, 32 px). Alinhe tudo a uma grade.
- Texto do corpo com 16 px no celular; linha com 45 a 75 caracteres no desktop.
- Tabela larga no celular vira lista de cartões ou rola dentro do próprio quadro, nunca a página inteira.
- Área de toque com pelo menos 44 × 44 px; botões não ficam colados.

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

## Verificar antes de entregar
- Abra a tela nas três larguras. Se houver navegador automatizado no projeto, tire captura e confira.
- Teste com texto longo, lista vazia e erro do servidor.
