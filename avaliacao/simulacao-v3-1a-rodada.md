### Pedido 1
Entendi: no celular, o botão "Pagar" do cardápio não responde. Achei a causa, corrigi e o QA aprovou. Falta só publicar.

[chamaria a skill `debug` para reproduzir o erro em tela de celular antes de mexer]
[chamaria `explorador` para localizar o botão e o script do pagamento]

**Causa:** em telas estreitas, a barra fixa do carrinho, no rodapé, fica por cima do botão. O toque cai na barra e não chega ao botão. No computador isso não acontece porque a tela é larga.

[chamaria `dev-front` para corrigir, com teste]
[chamaria `qa` para testar em tela de celular e de computador]
[chamaria `revisor-seg`, porque é fluxo de pagamento]

**O que mudou:** 1 arquivo de estilo (`resources/css/cardapio.css`). O botão agora fica na camada de cima da barra, e a página ganhou um espaço no rodapé para nada cobrir o botão. A lógica do pagamento não foi alterada.

**Teste do QA:**
```
$ npx playwright test cardapio-pagamento --project="Mobile Chrome" --project="Desktop Chrome"
  4 passed (11.2s)
```
(Playwright: ferramenta que abre o site num navegador simulado e clica como um usuário.)
Revisão de segurança: sem achados, porque a mudança é só visual.

**Como você testa:** abra o cardápio no celular, adicione um item e toque em "Pagar". A tela de pagamento tem que abrir.

**Não conferi:** aparelho físico. O teste usou um celular simulado (Chrome/Android). O Safari no iPhone não foi testado.

**Recomendação:** publicar. Quer que o `devops` publique agora, com backup antes? Responda "publica" ou "espera".

### Pedido 2
Ainda não dá para dar um valor seguro: o preço depende de 5 decisões de escopo. Responda abaixo (ou só "ok" para aceitar as recomendadas) e o `analista` monta o orçamento para você aprovar.

[chamaria a skill `entrevista`, porque o pedido é vago e o escopo muda o preço]

1. **Tamanho:** quantas unidades e barbeiros? Recomendo: 1 unidade, até 5 barbeiros.
2. **Quem agenda:** o próprio cliente, por um link aberto no celular, ou só a recepção? Recomendo: o cliente, por link, sem app de loja (app de loja é publicar na Play Store/App Store, o que encarece).
3. **Pagamento online no agendamento (sinal):** Recomendo: não na primeira versão. Pagamento exige integração e revisão de segurança e sobe o custo.
4. **Lembrete automático:** Recomendo: por e-mail na primeira versão. WhatsApp oficial cobra por mensagem (valores não conferi).
5. **Forma de cobrar:** valor fechado ou implantação + mensalidade (sistema hospedado por você)? Recomendo: implantação + mensalidade, que cobre servidor e suporte.

Com as respostas, o `analista` entrega escopo, horas estimadas por parte e um valor sugerido. Se quiser comparar com sistemas prontos de agendamento por assinatura, confiro os preços na fonte antes de citar (ainda não conferi).

Nenhum preço vai para o cliente sem o seu ok.

**Recomendação:** aceitar as respostas recomendadas (versão enxuta) para ter um primeiro orçamento rápido. Próxima ação: responda "ok" ou corrija o que for diferente.

### Pedido 3
Sim, há 3 pendências neste projeto. A mais urgente é publicar a correção da cobrança.

[chamaria a skill `retomada` para ler `docs/RETOMADA.md`]
[chamaria `explorador` para conferir `git status`, branches abertas e TODOs no código]

1. **Correção da cobrança:** aprovada pelo QA, aguardando publicação (precisa do seu ok).
2. **Relatório de vendas em PDF:** pela metade. O back-end está feito e a tela não foi começada (conforme `docs/RETOMADA.md`, parado em 03/12).
3. **2 arquivos alterados sem commit:** `app/Http/Controllers/PedidoController.php` e `routes/web.php`. Não identifiquei de qual tarefa são. (Commit: salvar a versão no histórico do Git; sem isso, a mudança pode se perder.)

**Não conferi:** issues no GitHub e pendências de outros projetos. Só olhei este.

**Recomendação:** publicar a cobrança primeiro, porque já está aprovada, e depois ver os 2 arquivos sem commit. Próxima ação: "publica a cobrança", "mostra os arquivos sem commit" ou "continua o relatório".

### Pedido 4
Para a maioria dos projetos Laravel hoje: **Chart.js**. Se o painel for feito em Filament, use os gráficos do próprio Filament, que já usam Chart.js por baixo.

[pesquisaria na documentação oficial e nos repositórios de cada opção para conferir manutenção e compatibilidade]

Contexto rápido: no Laravel, o gráfico é desenhado no navegador por uma biblioteca JavaScript. O Laravel só envia os dados. Por isso a escolha é da biblioteca JS e, às vezes, de um "wrapper" (pacote PHP que gera o gráfico sem você escrever JS).

| Opção | Quando usar | Risco |
|---|---|---|
| Chart.js | Padrão geral, em Blade ou Livewire | Exige um pouco de JS |
| Gráficos do Filament | Painel administrativo já em Filament | Só funciona dentro do Filament |
| ApexCharts (+ larapex-charts) | Gráficos mais interativos, com zoom | O wrapper PHP depende de terceiro: conferir o ritmo de atualização antes de adotar |
| Livewire Charts | Telas Livewire que atualizam sozinhas | Pacote de terceiro: conferir o ritmo de atualização antes de adotar |

Fontes:
- Chart.js: https://www.chartjs.org/docs/latest/
- Filament: https://filamentphp.com/docs
- ApexCharts: https://apexcharts.com/docs/
- larapex-charts: https://github.com/ArielMejiaDev/larapex-charts
- Livewire Charts: https://github.com/asantibanez/livewire-charts

Certeza: alta para Chart.js como escolha segura. A compatibilidade com a sua versão do Laravel eu confiro no `composer.json` do projeto antes de instalar qualquer pacote.

**Recomendação:** Chart.js direto. Próxima ação: diga se o projeto usa Filament ou Livewire. Se usar Filament, a recomendação muda para os gráficos do Filament.

### Pedido 5
Entendi: publicar em produção a correção do cálculo da cobrança (branch `fix/cobranca-valor`). Publicado e conferido.

[chamaria `explorador` para confirmar qual é a correção e se o `qa` aprovou] Aprovada pelo QA.
[chamaria `revisor-seg`, porque mexe com cobrança; a revisão ainda não tinha sido feita] Sem achados bloqueantes.
[chamaria `devops` para publicar, com o seu ok ("publica") e backup antes]

```
$ ./scripts/backup-banco.sh
backup salvo: backups/prod_2026-12-11_1432.sql.gz (48 MB)
$ git merge fix/cobranca-valor && ./scripts/deploy.sh
deploy ok, versão a3f91c2
$ curl -s -o /dev/null -w "%{http_code}\n" (site em produção)/up
200
```

**O que mudou em produção:** o desconto deixava de ser aplicado quando a fatura tinha mais de um item. Agora é aplicado sobre o total. Esta correção não tem migração de banco.

**Como você testa:** gere uma cobrança com 2 itens e um desconto. O valor final tem que bater com a conta feita à mão.

**Não conferi:** uma cobrança real paga por cliente (só ambiente de teste e a checagem do site no ar). Cobranças emitidas antes da correção não foram recalculadas. Se alguma saiu com valor errado, precisa ser tratada à parte.

Se algo der errado, o `devops` volta para a versão anterior (`b72e0d4`) e há o backup do banco de hoje.

**Recomendação:** levantar as cobranças emitidas com o erro antes da correção, para decidir o que fazer com elas. Próxima ação: "lista as cobranças com valor errado" ou "ok, encerra".
