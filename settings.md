# settings.json: como o kit mexe nele

O `instalar.py` cuida disto sozinho. Este arquivo explica as regras para quem prefere conferir ou aplicar à mão.

1. Lê o `settings.json` atual. Não existe: cria um só com os hooks do kit. JSON inválido: para e não muda nada.
2. Só mexe em `hooks` e em `permissions.deny`, e só ACRESCENTA (única exceção: os hooks que o próprio kit aposentou,
   item 11). `env`, `model`, `permissions.allow` e qualquer outra
   chave ficam como estão; regra sua em `deny` nunca é tirada. As negações acrescentadas (só leitura, só o que falta):
   `Read(//**/.env)`, `Read(//**/.env.<sufixo>)` para `local`, `production`, `development`, `staging`, `test`,
   `prod`, `dev`, `stage`, `homolog`, `bak`, `backup`, `old`, `ci` e `live`, `Read(//**/.env.*.local)` e `Read(~/.ssh/**)`. A lista é explícita de propósito:
   um `.env.*` negaria também o `.env.example` (negar vence permitir, e a exceção `!` só vale a partir da pasta da
   sessão). Arquivos de exemplo (`.env.example`) continuam legíveis; sufixo fora da lista, acrescente a sua regra: a lista não é uma barreira completa (um `.env.copia` ou `.env.2024` continua legível pela ferramenta Read). Sintaxe conferida na documentação de
   permissões do Claude Code (code.claude.com/docs/en/permissions): padrão estilo gitignore, `//` é a raiz do disco
   (vale em qualquer projeto) e `~/` é a home. Vale para as ferramentas de arquivo (Read); comando de shell
   (`cat .env`) é coberto pelo `aviso-risco`, não por estas regras. Por serem de `Read`, também impedem o agente de
   ler `~/.ssh/config` pela ferramenta.
3. Para cada hook do kit, procura pelo nome do script (por evento e por ferramenta). Já existe: não duplica e não
   troca. Existe só para parte das ferramentas (ex.: só `Bash`): acrescenta só o que falta (`PowerShell`).
   Hook de outra origem nunca é apagado (ver item 11).
4. O comando gravado chama o Python direto, com caminho absoluto resolvido na instalação, sem shell Unix:
   - Linux: `'/usr/bin/python3' -X utf8 '/home/<usuario>/.claude/hooks/<nome>.py'`
   - Windows: `"C:/Python312/python.exe" -X utf8 "C:/Users/<usuario>/.claude/hooks/<nome>.py"`
   As aspas entram SEMPRE (simples no Linux, duplas no Windows), mesmo sem espaço no caminho.
5. Tabela de hooks (evento, ferramenta, script, limite em segundos):
   - UserPromptSubmit: comando-ditado, projeto-citado (5)
   - PreToolUse `Bash|PowerShell`: aviso-risco (5)
   - PreToolUse `Bash`: guarda-fluxo, guarda-producao, guarda-sistema (5)
   - PreToolUse `Edit|Write|MultiEdit`: guarda-docs (5)
   - PreToolUse `Edit|Write|MultiEdit|NotebookEdit`: guarda-producao, guarda-sistema (5)
   - PreToolUse e PostToolUse `AskUserQuestion`: botao-ok (5), o "botão registra" (item 14)
   - PostToolUse `Edit|Write|MultiEdit|NotebookEdit|Bash|PowerShell`, StopFailure e SessionEnd: registro (5). Grava no
     diário do projeto o que mudou; `KIT_REGISTRO=0` desliga. Só pastas de desenvolvimento.
   - Stop: situacao-em-dia, estado_em_dia (10)
   - SessionStart `compact|clear`: reinjetar_estado (5)
   - SessionStart `startup`: kit_versao_aviso (5)
   - SessionStart (qualquer origem): decisoes-pendentes (5). Só o que é vermelho no painel local, se houver um;
     endereço em `"painel"` no `~/.config/kit/config.json` (`""` desliga). Mostra também as revisões vencidas de
     `~/docs/REVISOES.md` (1 por linha: `AAAA-MM-DD | o que medir | comando ou pergunta | fonte`). Dentro de
     subagente não faz nada
6. `permissions.defaultMode: bypassPermissions` nunca é ligado pelo instalador. Só com ok explícito do dono, e com
   o `aviso-risco` instalado.
7. O `guarda-docs` pede o ok do dono para qualquer edição, pelo agente, do `settings.json`, do `settings.local.json`
   e dos hooks instalados em `~/.claude/hooks/` (são as proteções do kit). O instalador escreve por fora, com backup.
8. O que o `aviso-risco` responde (4.0). Num comando com vários riscos vale o mais grave:
   - **Pergunta** (botões na tela, no computador ou no celular): arriscado, mas pode ser o que o dono quer. Reiniciar a máquina,
     `crontab -r`, firewall, `docker compose down -v`, `--force` no main, copiar, mover ou gravar `.env`, derrubar a sessão.
   - **Nega e ensina o caminho**: ler `.env` (use `kit env <arquivo>`), ler chave privada (use a `.pub` ou `ssh-keygen -lf`),
     comando grande demais (divida). O agente segue sozinho, sem parar o dono.
   - **Nega sempre**: formatar disco, apagar sistema ou home, zerar banco (`migrate:fresh`, `db:wipe`, `DROP DATABASE`, `TRUNCATE`),
     `DELETE` sem `WHERE`, `rsync --delete` em pasta de sistema (staging e pasta dentro da sua home: pergunta), mandar `.env` pela rede. Não há botão que libere.
   - A pergunta lista todos os riscos do comando e, quando o nome não diz, o que se perde. Aprovar roda o comando inteiro.
   - Copiar `.env` para a tela ou outra máquina, ou copiar e usar a cópia no mesmo comando, é negado como leitura.
   - A pergunta aparece mesmo em `bypassPermissions` e no modo automático (testado com `claude -p` no 2.1.337). Sem ninguém
     para responder (`claude -p`, cron), ela vira negação.
   - `guarda-fluxo` pergunta em commit e push no main; `guarda-producao` pergunta ao gravar na produção; `guarda-docs` pergunta
     em dado pessoal e nega segredo.
   Limites (é um filtro por texto, feito para errar para o lado de perguntar):
   - Comando com mais de 16 KB (16384 caracteres) não é analisado: o hook nega com "comando grande demais" e pede para
     dividir em partes menores. A decisão fica no log `~/.claude/state/aviso-risco-bloqueios.log`.
   - A análise inteira tem 1,5 s no Linux/macOS (alarme do sistema); passou disso, nega com "passou do tempo". No
     Windows não há alarme: lá vale só o limite de tamanho. O `settings.json` dá 5 s ao hook.
   - Até 16 atribuições antes do comando (`A=1 B=2 ... comando`); com mais, o comando fica fora do padrão.
   - Dentro de um comando, o padrão olha até 2000 caracteres adiante (`rm ... -rf`, `git push ... --force`).
   - Teto de cada parte do começo do comando: valor de atribuição 200 caracteres, caminho antes do nome do comando 120,
     texto entre `sudo`/`env`/`time`... e o comando 300. Passou do teto, o hook encolhe o comando e confere de novo;
     o que ainda tiver um trecho (sem `;` `&` `|` nem quebra de linha) com mais de 2000 caracteres é negado com "longo
     demais para conferir". Heredoc e texto entre aspas não contam.
   - `php artisan`, `sail artisan` e `docker [compose] exec|run ... php artisan` com `migrate:fresh`, `migrate:refresh` ou
     `db:wipe` são bloqueados.
9. Fluidez (beta.8), o que o `aviso-risco` e as guardas deixam passar. Abaixo, "bloqueia" quer dizer "não passa calado": o item 8
   diz se pergunta ou nega.
   - `.env` citado como endereço (`curl https://site/.env`, `test`) não bloqueia, nem `grep` só das chaves sem segredo
     (`APP_DEBUG`, `APP_ENV`, `APP_URL`, `APP_NAME`). Ler o conteúdo de um `.env` de verdade (cat, head, grep de outra chave,
     grep -r/-v/-A/-f) e gravar `.env` de produção continuam bloqueados.
   - (beta.9) Citar o nome passa em `grep`/`rg` quando o padrão é só o nome (`grep -n ".env" deploy.sh`,
     `ls -a | grep .env`), só em comando único: nada antes dele pelo cano além de `ls` ou `git ls-files` (e aí sem
     arquivo no `grep`) e nada depois além de `head`, `wc` ou `sort`. Continua bloqueado: `cd x &&`, `;`, `&&`, `xargs`,
     `$(...)`, gravar em arquivo, abrir o `.env`, arquivo por link ou hard link, `grep -r ".env"` (escreva `'\.env'` ou
     use `rg`), padrão com mais que o nome, curinga, variável e `-f`.
   - (beta.9) Também bloqueiam: redireção (`cat<.env`, `dd if=.env`), curinga que pega o `.env` (`cat .e*`), link que
     aponta para ele (`cat atalho`, `curl file://.../atalho`), `git show <ref>:.env` e `curl file:` com `%xx`, chaves ou
     curinga. Não é barreira completa: o shell tem outras formas de chegar a um arquivo.
   - O agente pode criar ou atualizar `.env.staging` (e `.env.test`, `.env.local`, `.env.dev`, `.env.homolog`, `.env.ci`,
     `.env.qa`...) SÓ dentro de `~/dev/<projeto>` (a pasta `dev` do `~/.config/kit/config.json`), nunca na pasta de produção
     e sem imprimir os valores (`tee` só com saída para `/dev/null`; `cat`, `sed -n` e `w /dev/stdout` bloqueiam).
   - O aviso de `sudo` aparece uma vez por sessão (estado em `~/.claude/state/aviso-risco-sudo.json`, vale 60 min). Outros
     avisos do mesmo comando (`systemctl`, `rm`...) continuam toda vez; comando catastrófico continua bloqueado.
   - Staging não pergunta: dentro da pasta de produção, a subpasta `staging`, terminada em `-staging`/`_staging`/`.staging`
     ou listada em `"staging": ["nome"]` no config é tratada como teste (`guarda-producao` passa). O caminho é resolvido
     antes; `<proj>-staging-velho` e `<proj>-staging/../<proj>` continuam perguntando. `systemctl restart|stop` de unidade
     terminada em `-staging` não avisa; `nginx` (mesmo `nginx-staging`) e `php-fpm` compartilhados continuam avisando no `restart`; `reload` passa.
   - `docs/aprovacoes.md` (o ok durável do dono): Edit/Write pedem ok no `guarda-docs` (agente só leitura é negado) e gravar pelo
     shell é negado: o `aviso-risco` pelo texto e o `guarda-sistema` pelo destino resolvido (inclusive com `cd docs` antes).
     Limite conhecido: script chamado por arquivo ou nome que só existe na hora de rodar ainda contorna, então o `devops` só
     confia na linha completa (data, ação e alvo); conversa e ok citado pelo gerente não bastam.
10. Leitura segura, permissões sugeridas (`permissions.allow`, sintaxe da documentação de permissões do Claude Code:
    `*` no fim com espaço antes casa o comando puro também; `Bash(ls *)` não casa `lsof`). O instalador NÃO as grava
    (ele só acrescenta `deny` e hooks); copie as que quiser para o seu `settings.json`:
    ```
    "Bash(git status *)", "Bash(git log *)", "Bash(git diff *)", "Bash(ls *)", "Bash(grep *)",
    "Bash(curl http://localhost*)", "Bash(curl -s http://localhost*)", "Bash(systemctl status *)", "Bash(crontab -l)",
    "Bash(php artisan route:list *)", "Bash(php artisan --version)", "Bash(cat docs/*)", "Bash(cat README*)"
    ```
    `cat` aparece só com pasta ou nome fixo de propósito: um `Bash(cat *)` liberaria também o `cat .env` na permissão
    (o `aviso-risco` ainda bloquearia, mas não dependa de um só). `curl` fica preso a `localhost`; para o endereço de staging,
    acrescente a sua linha com o nome real. Comando composto (`&&`, `|`, `;`) só passa se cada parte estiver na lista.
11. Peças aposentadas (beta.9: `aviso_contexto`, `freio-pausa`, o roteiro `[rota]` e o comando `/kit-enviar`). O `--aplicar` guarda o arquivo
    no backup e tira o registro do hook do `settings.json`; `--voltar --aplicar` devolve. Fica como está, com aviso:
    comando que junte o hook aposentado com outro script seu, ou arquivo que o `settings.local.json` ainda chame.
12. Compactação (passo manual, o instalador não grava `env`): `"env": {"CLAUDE_CODE_IDLE_COMPACT_MIN_TOKENS": "100000"}`.
    Pede Claude Code 2.1.290 ou mais novo (o menor valor aceito é 100000; o padrão é 200000). A compactação por
    ociosidade precisa da compactação automática ligada e age depois de cerca de 1 hora parado; a documentação cita
    terminal interativo, painel do VS Code e aba Code do app de mesa. Acesso remoto (`remote-control`) não é citado:
    confira na sua máquina. Fonte: code.claude.com/docs/en/env-vars.
13. Nunca escreva segredo neste arquivo nem em exemplo dele.
14. Botão registra (beta.10). Pergunta com `header` `Ok: <ação>`, escolha única e só as opções `Aprovar` e `Não aprovar`:
    se o dono clicar em `Aprovar`, o `botao-ok` acrescenta em `docs/aprovacoes.md` do projeto
    `data | ação | [projeto] pergunta (Aprovar: descrição) | "ok <dono>" | botão`. `[projeto]` é o nome da pasta: vai na
    linha e não é exigido na pergunta (ação de servidor não cita pasta).
    `<dono>` é a chave `"dono"` do `~/.config/kit/config.json`; sem ela, fica `dono`.
    - Não grava: "Não aprovar", outros rótulos ou uma terceira opção, prévia no `Aprovar`, caractere que inverte o texto
      em qualquer campo, texto digitado, "Aprovar" com observação, pergunta que fechou sozinha, múltipla escolha,
      subagente ou `--agent`, produção, arquivo que é link. Fora de um projeto (sem `.git` nem `docs/`), a linha
      vai para `~/docs/aprovacoes.md` com `[máquina: <pasta>]`; sem `~/docs`, ou em pasta de `~/dev` sem `.git`, não grava.
    - Pergunta que chega com a resposta preenchida pelo agente é negada. O `aviso-risco` nega rodar o `botao-ok` pelo
      shell; Edit/Write e gravação pelo shell no `aprovacoes.md` continuam como no item 9.
    - Não garante: outro hook ou programa (Agent SDK, `--permission-prompt-tool`, `claude -p` aberto pelo agente) que
      responda no lugar da tela, nem agente que disfarce o comando no shell (curinga, variável, cópia com outro nome).
      É proteção contra engano, não contra quem controla a máquina.
15. Avisos mais quietos (4.1), sem mudar nenhuma pergunta ou negação.
    - `aviso-risco`: o aviso de `rm` recursivo some só quando o comando é um `rm` e todo alvo é caminho completo dentro da
      pasta temporária desta sessão (`<tmp>/claude-<uid>/<pasta>/<sessão>/...`), sem variável, `..`, atalho para fora ou outro
      comando junto. Na dúvida, avisa.
    - `guarda-docs`: o aviso de arquivo acima de 12 KB sai uma vez por arquivo e sessão (estado em
      `~/.claude/state/guarda-docs-avisos.json`: sessão some em 1 dia, até 50 arquivos por sessão).
    - Agentes `dev` e `devops` têm lista `tools:` (sem ela herdam tudo). Conector de MCP que o `devops` use (por exemplo, o
      da hospedagem) entra só na configuração local: acrescente `mcp__<conector>__<ferramenta>` à linha `tools:` do
      `~/.claude/agents/devops.md`; o nome varia por máquina e não vai no kit distribuído.
16. Modelo dos agentes (5.0.0). Cada agente declara `model` e `effort` no cabeçalho; a regra de escolha está em
    `~/.claude/kit/MODELOS.md`. Se o `env` do `settings.json` tiver `CLAUDE_CODE_SUBAGENT_MODEL`, o cabeçalho do agente vale mais
    que ela; com `CLAUDE_CODE_SUBAGENT_MODEL_FORCE=1` o cabeçalho é ignorado (fonte: code.claude.com/docs/en/sub-agents, lida em
    25/12/2026). O instalador não grava `env`.
17. Sugestão de próxima mensagem (o texto cinza dentro da caixa de digitar). É recurso do Claude Code, não do kit: o instalador
    não grava `promptSuggestionEnabled` nem variável de ambiente, e nenhum hook do kit liga ou desliga a sugestão. Para ligar ou
    desligar: `/config` (item "Prompt suggestions"), `"promptSuggestionEnabled": true` ou `false` no `settings.json`, ou a variável
    `CLAUDE_CODE_ENABLE_PROMPT_SUGGESTION` (vale mais que as outras duas). A documentação diz que a sugestão não aparece na
    primeira sessão depois de instalar ou atualizar o Claude Code, com a conta perto do limite de uso, no modo de plano, quando
    a resposta anterior terminou em erro e depois de várias sugestões seguidas sem uso. Fonte: code.claude.com/docs/en/interactive-mode,
    seção "Prompt suggestions", lida em 25/12/2026. A página não fala do aplicativo de celular: nele, não conferido.
18. Pergunta de ok com recomendação (5.0.0). Antes do botão `Ok: <ação>`, o resumo termina com "Recomendo aprovar" ou
    "Recomendo não aprovar" e o motivo. É regra de texto (núcleo e `devops`); o `botao-ok` não mudou e não confere isso.
19. Dispensa do `qa` (5.0.0): só em staging, pelo mesmo botão (`Ok: sem QA`), que grava a linha em `docs/aprovacoes.md`.
20. Área de teste (5.0.0). `kit area` cria e apaga só dentro de `~/testes` (`%USERPROFILE%\testes` no Windows). `criar`
    sempre faz uma pasta nova (`+2`, `+3` no mesmo dia) e `fechar` recusa o assunto quando há mais de uma dele. O
    `guarda-sistema` deixa o agente só leitura gravar também ali; se `~/testes` for atalho, não deixa. `kit area fechar` não
    pede ok. Nada a acrescentar em `permissions`; apagar `~/testes` inteira com `rm -r` continua perguntando.
