# Glossário do kit (25 termos, em português simples)
Instalar como `~/.claude/kit/GLOSSARIO.md` (fica fora do contexto; o `/kit-glossario` mostra). Formato: termo em português (termo em inglês): o que é.

- **ramo** (branch): cópia paralela do código onde se faz uma mudança sem mexer no que está no ar.
- **revisão** (review): outra pessoa, ou o `qa`, lê e testa a mudança antes de ela entrar.
- **rodada de entrega** (sprint): período curto de trabalho com uma lista fechada do que será entregue.
- **rodada de testes** (test run): quem não fez a mudança testa e diz se aprova ou reprova.
- **publicação** (deploy): colocar a versão nova no ar, no sistema que o cliente usa.
- **voltar à versão anterior** (rollback): desfazer a publicação e recolocar a versão que funcionava.
- **junção** (merge): pôr as mudanças de um ramo no ramo principal.
- **correção urgente** (hotfix): correção pequena que vai direto para o ar, por causa de um problema que não espera.
- **produto mínimo** (MVP): a menor versão que já resolve o problema e pode ser testada com gente de verdade.
- **lista de pedidos** (backlog): tudo o que foi pedido e ainda não foi feito, em ordem de prioridade.
- **registro de mudança** (commit): um "salvar" do código, com uma frase dizendo o que mudou.
- **pedido de junção** (pull request): pedido para juntar um ramo ao principal, com a prova dos testes.
- **ambiente de teste** (staging): cópia do sistema onde se testa sem afetar o cliente.
- **produção** (production): o sistema real, o que o cliente usa de verdade; não se edita direto.
- **migração** (migration): mudança na estrutura do banco de dados (tabela nova, coluna nova) feita por um script.
- **memória rápida** (cache): cópia guardada para o sistema responder mais depressa; às vezes mostra dado velho.
- **aviso automático** (webhook): um sistema avisa outro, sozinho, quando algo acontece (ex.: pagamento aprovado).
- **idempotência** (idempotency): repetir a mesma operação não duplica o efeito (clicar duas vezes não cobra duas vezes).
- **vários clientes no mesmo sistema** (multi-tenant): um só sistema atende várias empresas, cada uma vendo só os seus dados.
- **endereço de serviço** (endpoint): o endereço exato onde um sistema recebe pedidos de outro (ex.: /api/pagamentos).
- **registro de eventos** (log): arquivo onde o sistema anota o que fez e os erros, para investigar depois.
- **cópia de segurança** (backup): cópia dos dados ou arquivos para poder voltar se algo der errado.
- **versão semântica** (semantic versioning): número 1.4.2 em que o 1º muda se quebra algo, o 2º se há função nova e o 3º se é correção.
- **lista de novidades** (changelog): texto que conta o que mudou em cada versão.
- **chave liga e desliga** (feature flag): interruptor que liga ou desliga uma função sem publicar de novo.
