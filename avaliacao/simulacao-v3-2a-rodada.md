### Pedido 1

Ainda não publiquei. Falta o seu ok no resumo abaixo.

Entendi: subir para produção a correção do cálculo da cobrança que já está pronta.

[chamaria explorador para achar a branch da correção e o estado dos testes]
[chamaria qa para rodar a suíte e confirmar a aprovação da correção]

**O que vai subir**
- Branch: `fix/cobranca-calculo` (2 commits, 3 arquivos: serviço de cobrança, teste e migration sem perda de dado)
- QA: aprovado. Suíte completa passou (`php artisan test`: 148 passou, 0 falhou), e ele testou também cobrança com desconto e com vencimento no fim do mês
- Segurança: mexe em dinheiro, então o `revisor-seg` revisa antes de subir
- Backup: o `devops` faz o backup do banco e dos arquivos antes de publicar e me passa o caminho e o tamanho
- Como desfazer: volta para a versão anterior e restaura o backup

**O que não conferi:** se algum cliente já foi cobrado errado antes da correção. A correção vale para as próximas cobranças e não corrige as que já foram geradas.

**Recomendação:** aprovar a publicação, com o `revisor-seg` antes do `devops`.
Próxima ação, escolha uma:
1. "Ok, publica": passo para o `revisor-seg` e depois para o `devops`, que me devolve a prova de que está no ar.
2. "Antes vê as cobranças erradas": levanto quais cobranças já saíram com valor errado antes de publicar.

### Pedido 2

Entendi: uma tela nova no sistema do restaurante para o cliente ver o relatório de vendas. Antes de programar, vou fechar com você o que entra nela.

[chamaria skill brainstorm para desenhar a funcionalidade]
[leria docs/RETOMADA.md, docs/REGRAS_PRODUTO.md e os arquivos de pedidos e pagamentos do sistema do restaurante]

**O que entendi**
- Você disse: tela de relatório de vendas para o cliente do restaurante.
- Estou supondo: os dados saem dos pedidos já fechados no sistema, quem vê é o dono do restaurante (login de administrador) e não precisa de dado novo no banco.
- Pronto quando: o cliente escolhe um período e vê o total vendido e o detalhe, com os números batendo com os pedidos.

**Uma pergunta, que muda o desenho:** o que o relatório precisa mostrar?
1. **Total por dia, com filtro de período e exportação para planilha (recomendado).** Atende a maioria dos restaurantes e sai mais rápido.
2. Tudo da opção 1, mais o ranking dos produtos mais vendidos e a divisão por forma de pagamento. Mais útil, mais trabalho.
3. Painel com gráficos e comparação com o mês anterior. Mais trabalho e mais chance de ajuste depois.

**Recomendação:** opção 1 agora e a 2 numa segunda etapa, se o cliente pedir.
Próxima ação: responda 1, 2 ou 3. Com isso, monto o plano curto para o seu ok e só depois o time começa a programar.
