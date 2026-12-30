# Guia de design comum

Um guia só para todos os sistemas do mesmo dono. A skill `frontend` manda ler este arquivo antes de qualquer tela.
Quem preenche: o dono, com o agente de visual. Quem programa não muda o guia: propõe no relato.
Enquanto uma seção disser "a definir", vale a identidade que o projeto já tem e as regras da skill `frontend`.

Como o guia chega às máquinas: ele faz parte do kit e é atualizado junto com ele. Preenchido ou mudado no `~/.claude`, o
instalador não o substitui mais (avisa e mostra onde está o do kit novo). Arquivo de apoio (ex.: `tokens.css`)
entra na mesma pasta e no MANIFESTO.txt.

## 1. Tokens
Nomes fixos, usados em todos os sistemas. O valor muda aqui e em mais nenhum lugar.
- Cores (fundo, superfície, texto, texto fraco, borda, ação principal, sucesso, aviso, erro), com o contraste medido: a definir.
- Tema escuro (as mesmas cores, com os valores do escuro): a definir.
- Tipografia (fonte de título, corpo e número; tamanhos e pesos): a definir.
- Espaço, canto e sombra (as escalas): a definir.

## 2. Botão
- Tipos (principal, secundário, perigoso, só texto), tamanhos e altura mínima de toque: a definir.
- Estados (normal, foco, passando por cima, desativado, trabalhando): a definir.
- Regra de uso (quantos principais por tela, verbo no rótulo): a definir.

## 3. Menu
- Estrutura no computador e no celular (lateral, topo, inferior), item ativo e ordem dos itens comuns: a definir.
- Onde ficam conta, sair e troca de sistema: a definir.

## 4. Outros componentes
- Cartão, formulário (campo, rótulo, erro), tabela, aviso, janela de confirmação: a definir.
- Estados de dados (carregando, vazio, erro): a definir.

## 5. Como aplicar num projeto
- Onde o projeto importa os tokens e os componentes: a definir.
- Desvio do guia: só em `docs/design.md` do projeto, uma linha por desvio, com o motivo.
- Como conferir: captura em 390 e 1280 px (`kit shot`) ao lado de outra tela do mesmo dono.

## 6. Histórico do guia
- (data) versão do guia e o que mudou: a definir.
