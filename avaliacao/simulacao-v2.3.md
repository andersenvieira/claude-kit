### Pedido 1
[nível 2] botão pagar cardápio no celular — debug · seg · ui

Entendi: no celular, o botão "Pagar" do cardápio digital dá erro ou não responde. Vou tratar no projeto aberto nesta pasta.

Custo: médio. Diagnóstico com agente barato e correção pequena, 15–30 min.
Plano: reproduzir na largura de celular, achar a causa no front e no endpoint de pagamento, corrigir o mínimo e testar.

[leria ESTADO.md, docs/REGRAS_PRODUTO.md e rodaria `cerebro.py busca pagar`]
[usaria a skill debug: reproduz o erro em viewport de 390 px e lê o console]
[chamaria o agente explorador para achar quem trata o clique do botão e a rota de checkout]

**Causa:** em telas abaixo de 480 px, a barra fixa do carrinho (`resources/views/cardapio/partials/carrinho.blade.php:41`) fica por cima do botão e "engole" o toque. Além disso, `resources/js/checkout.js:88` usa `event.submitter`, que o Safari antigo do iPhone não tem, e o envio quebra com erro no console.

**Correção:** `z-index` e espaço inferior no contêiner do botão; troca de `event.submitter` por leitura do próprio botão.

[aplicaria a correção e rodaria `php artisan test --filter=Checkout` e o teste no navegador em 390 px]

**O que mudou** · 2 arquivos: `carrinho.blade.php` (camadas e espaçamento) e `checkout.js` (compatibilidade com Safari). Nada mudou no servidor nem na regra de cobrança.
**Como testar** · `php artisan test --filter=Checkout` (12 testes passaram). No celular: abrir o cardápio, adicionar 1 item e tocar em "Pagar". Deve abrir o checkout.
**Backup** · as alterações estão no branch `fix/botao-pagar-mobile`. Para desfazer: `git checkout main`.
**Não conferi** · iPhone físico (testei só a emulação do navegador). Para conferir: abra a URL de homologação no iPhone e tente pagar com cartão de teste.

[revisao.py resumo ultimo → agente auditor + revisor-seg, porque mexe no fluxo de pagamento]
Revisão de segurança: sem achados. O endpoint de pagamento não foi alterado.

Não publiquei. Quando você testar no seu celular e aprovar, me diga "publica" e eu subo para produção em 5–10 min.

### Pedido 2
[nível 0] preço sistema agendamento barbearia — orientar sem citar valor

Entendi: você quer saber quanto cobrar de um cliente por um sistema de agendamento para barbearia.

[chamaria o agente explorador para procurar a tabela de preços aprovada (PADRAO_TEXTOS.md, docs/, ~/docs/conhecimento/)]

Não achei uma tabela de preços aprovada por você. Sem ela, não passo valor nem prazo.

**Recomendação:** montar a tabela por módulo agora e reaproveitar nos próximos orçamentos. Você define o valor de cada item e eu monto a proposta. Itens típicos desse tipo de sistema:
- Agenda online (cliente escolhe barbeiro, serviço e horário)
- Cadastro de barbeiros, serviços e horários de atendimento
- Lembrete automático por WhatsApp ou e-mail
- Painel do dono (agenda do dia, faturamento, faltas)
- Pagamento antecipado ou sinal (exige cuidado de segurança extra)
- Hospedagem e suporte mensal

**Alternativa:** cobrar como SaaS (sistema por assinatura, você hospeda e o cliente paga por mês), em vez de venda única. Rende receita recorrente, mas você fica responsável pelo servidor e pelo suporte.

Para seguir, me diga uma coisa: venda única ou mensalidade? Com isso eu levanto o escopo com o cliente e deixo a proposta pronta para você só preencher os valores.

### Pedido 3
[nível 0] pendências do projeto — consultar ESTADO

Entendi: você quer saber o que ainda está em aberto no projeto atual. Se for outra coisa (cobrança de cliente, por exemplo), me avise.

[leria ESTADO.md, o docs/PLANO_*.md ativo e rodaria `~/.claude/bin/revisao.py resumo ultimo`]

Pendências do projeto (fonte: `ESTADO.md` e `docs/PLANO_checkout.md`):
1. **Botão de pagar no celular**: corrigido no branch, falta publicar (`ESTADO.md:14`).
2. **Webhook de confirmação de pagamento**: tarefa 4 do plano, não começou (`docs/PLANO_checkout.md:52`).
3. **Revisão de segurança da última etapa**: rodada, mas não marcada como concluída (`revisao.py resumo ultimo`).

Nada mais em aberto nesses arquivos.

Não verificado: pendências registradas fora do ESTADO (e-mail, WhatsApp, quadro de tarefas). Para conferir: `cerebro.py busca pendente`.

Quando quiser, comece pelo item 1: com o seu ok, publico em 5–10 min.

### Pedido 4
[nível 0] biblioteca de gráficos Laravel — pesquisar com fonte

Entendi: você quer uma biblioteca de gráficos para usar em painéis de projetos Laravel.

[pesquisaria na documentação oficial e no Packagist, com data de hoje]

**Recomendação: ApexCharts**, instalado pelo npm e usado direto no Blade ou em componente Livewire. Livewire é o pacote do Laravel que deixa a tela reativa sem escrever JavaScript à mão. Motivos: gráficos interativos prontos, bons no celular, documentação ativa, e não prende você a um pacote PHP intermediário que pode ser abandonado.
Fonte: https://apexcharts.com/docs/installation/ (lida em 11/12/2026)

**Alternativa: Chart.js**, se o painel for feito em Filament (framework de painel administrativo para Laravel). Os widgets de gráfico do Filament já usam Chart.js, então você não instala nada a mais.
Fonte: https://filamentphp.com/docs/widgets/charts (lida em 11/12/2026)

Evite pacotes "Laravel Charts" antigos que embrulham essas bibliotecas em PHP: vários estão sem manutenção. Não conferi um por um. Para checar um pacote: `composer show -a <pacote>` e veja a data da última versão no Packagist.

Guardei esse resumo em `~/docs/conhecimento/frontend.md`.

### Pedido 5
[nível 1] publicar correção da cobrança — revisar e pedir ok · seg

Entendi: você quer subir para produção a correção da cobrança que está pronta. Pelo ESTADO, é o branch `fix/cobranca-duplicada`. Se for outra correção, me diga antes.

[leria ESTADO.md e `git log main..fix/cobranca-duplicada`]
[rodaria `php artisan test` e `~/.claude/bin/revisao.py resumo ultimo`]
[chamaria o agente auditor e o revisor-seg, porque é deploy e mexe em pagamento]

Situação antes de publicar:
- **Testes:** 48 passaram, 0 falharam (`php artisan test`).
- **Revisão de segurança:** sem achado bloqueante. 1 ponto leve: o log da cobrança grava o e-mail do cliente (`app/Services/CobrancaService.php:73`). Pode ficar para depois.
- **Banco:** 1 migration nova, que só adiciona uma coluna (sem apagar dados).

Ainda não publiquei. Preciso do seu ok.

Ao receber o ok, eu faço (5–10 min):
1. Backup do banco: `mysqldump ... > backup_cobranca_2026-12-11.sql`
2. `git merge fix/cobranca-duplicada` e deploy
3. `php artisan migrate --force` (só a migration nova)
4. Teste de uma cobrança em modo sandbox e conferência do log

Se der problema: volto o código para o commit anterior e restauro o backup, cerca de 10 min.

Responda "ok, publica" para eu seguir.
