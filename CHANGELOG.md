# CHANGELOG

## 5.0.0
Menos regra e mais clara: resposta curta, modos de trabalho, modelo certo por agente, um fiscal para os agentes e uma
identidade visual só. Hook novo `guarda-sistema`: o que mexe no sistema passa pelo dono.

**Segurança: `guarda-sistema` (hook novo, Bash e Edit/Write)**
- Lista do que só lê: com `sudo`, ou sobre pasta do sistema (/etc, /opt, /usr/local, /root, cron, systemd), o que não está
  nela pergunta. journalctl, dmesg, ss e blkid só com opção de leitura; find só com teste e `-exec` de leitura; crontab só `-l`.
  O subcomando de apt, docker, ufw, certbot e afins é lido pulando só as opções conhecidas; opção desconhecida pergunta.
  `sudo deploy.sh` só passa quando é o da pasta de produção do config (caminho completo ou `./` dentro dela).
- Serviço: passam leitura, `reload` e restart/stop/start de unidade de staging. Outro verbo, opção que o hook não conhece,
  `service` e `/etc/init.d/` seguem a mesma regra.
- Banco: SQL por mysql, mariadb e psql (com ou sem sudo), com a opção solta, colada ou combinada (`-Ne`, `-tAc`, `-e"..."`,
  `--init-command`), passa só se lê ou grava em banco de teste; opção que o hook não conhece pergunta. Usuário, senha, FLUSH,
  KILL, `\!`, INTO OUTFILE e banco.tabela de outro banco perguntam. `artisan migrate`, `db:*` e `tinker` leem o banco como o
  Laravel (variável da linha, `export`, `.env.<APP_ENV>`, artisan de outra pasta), com opção antes ou depois do subcomando;
  `--database` de outra conexão pergunta.
- Código embutido (python, php, node, perl, ruby) que cita caminho da produção pergunta, grave ou não; o que abre banco ou
  grava em pasta do sistema também.
- Agendamento (crontab sem `-l`, at, batch, atrm, systemd-run --on-*), instalação global e baixar e rodar (`curl | bash`) perguntam.
- A pasta do Claude (~/.claude, ~/.claude-*, CLAUDE_CONFIG_DIR: settings, hooks, agents, skills), ~/.claude.json e o config do
  kit: gravação lida pelo hook pergunta, e comando fora da lista de leitura que recebe caminho de lá também. Passa o que o
  Claude Code grava no uso (state, projects, logs, memory).
- `docs/aprovacoes.md`: gravar, mover, apagar ou fazer atalho pelo shell é negado (o destino é resolvido, com `cd` antes ou
  não). O `devops` não aceita mais o ok "na conversa": só a linha.
- Agente só leitura (qa, revisor-seg, investigador, fiscal): gravação lida pelo hook só na pasta temporária, em `~/testes` e em
  `~/docs` (em `~/docs` não apaga); do git, leitura, troca de branch sem descartar, pull e o que for feito numa cópia na área de
  teste; comando fora das listas de leitura e de teste que recebe arquivo do projeto é negado.
- Comando grande demais para conferir em 3,5 s: pergunta (agente só leitura: nega), antes do limite de 5 s do hook.
- O comando é lido por um analisador de shell (aspas, `( )`, `$( )`, crase, heredoc, `sh -c`, `find -exec`, `cd` seguido), e
  segue, sem rodar nada, variável definida e usada (`export`, `for`), link criado por `ln`, curinga, chaves (`{a,b}`), o `w`
  do `sed`, `git archive -o` e `xargs`. As lacunas corrigidas viraram caso em `testes/casos_guarda_sistema_qa.tsv`.

**Limites do `guarda-sistema` (não coberto; passa sem pergunta)**
- É filtro do texto do comando, não isolamento. Não vê o que só existe na hora de rodar: variável do ambiente ou de comando
  anterior (`cd "$OLDPWD" && rm -rf src`), `cat lista | xargs`, `while read`, script chamado por arquivo, caminho montado
  dentro do código. PowerShell não é coberto.
- Caminho da produção passado ao intérprete como argumento ou variável (`python3 -c "..." <produção>/banco.sqlite`).
- Gravação feita por dentro do programa do `awk` (só o agente só leitura é barrado) ou por script do `sed` em arquivo (`-f`);
  `git config -f <arquivo>` (idem); curinga no destino depois de `cd $VAR`.
- Banco por `dropdb` ou `docker exec <contêiner> mysql -e` sem `sudo`; `composer run migrate`.
- `sudo` dentro de `flock`, `watch`, `su -c`, `time -p`, `ssh` ou `echo ... | bash`.
- Baixar e rodar em dois passos (`curl ... > x.sh; sh x.sh`) ou `curl ... | env bash`.
- Arquivos que rodam sozinhos depois: `~/.bashrc`, `~/.gitconfig`, `.git/hooks`, `~/.ssh`, `~/.config/systemd/user`,
  `<projeto>/.claude`, `~/.claude/memory`, `~/bin`.
- Senha na tela por `sudo grep -r` em pasta com `.env`. Código embutido que só lê arquivo do sistema, sem abrir banco.
- Agente só leitura ainda grava pelo código ou tarefa que ele roda para testar (`python3 -c`, script, `npm run`, `make`,
  `composer`, `artisan key:generate`, `find -exec sh -c`) e escreve por cima de arquivo em `~/docs`.
- Ao contrário, o agente só leitura é negado em leitura ou teste fora das listas quando recebe arquivo do projeto (`base64`,
  `paste`, `iconv`, `pdftotext`, `identify`, `uv run`, `poetry run`, `pipenv`, `coverage`, `bundle`, `rails`, `flutter`,
  `mocha`): rodar numa cópia em `~/testes`.
- `HOME=outra kit area fechar` muda a raiz. No Mac, `/etc` é link e gravação sem sudo lá pode não perguntar. Produção dentro
  de /srv ou /opt pergunta mesmo em staging.

**Área de teste (`kit area criar|listar|fechar`, novo)**
- Cópia de projeto, banco de teste, perfil de navegador e foto de tela vão para `~/testes/<projeto>/<data>-<assunto>`, não para
  o `/tmp`. Quem criou fecha ao terminar; sobra com mais de 7 dias é mostrada ao dono. Nada é apagado sozinho.
- `criar` sempre faz uma pasta nova (`+2`, `+3` no mesmo dia), então duas sessões com o mesmo assunto não se misturam.
  `fechar` recebe o nome da pasta; com o assunto, só age se houver uma única dele.
- `fechar` não pede ok e não sai de `~/testes`: nome validado, atalho (link, junção do Windows) e montagem não são
  percorridos, `~/testes` ou projeto que seja atalho é recusado. Somente leitura (como no `.git`) não trava o `fechar`.
- Agente só leitura passa a gravar também em `~/testes` (nada mais; não vale se `~/testes` for atalho). `kit shot` aceita
  `.png` de destino dentro da área.
- Limites: hardlink feito dentro da área continua apontando para o original; no Windows não foi testado em máquina real
  (somente leitura e junção testados por simulação).

**Situação desatualizada**
- `kit onde`, `kit pendencias` e o `projeto-citado` avisam em 1 linha quando há commit (produção configurada ou dev)
  depois do `atualizado:` da situação; `kit conferir` lista as vencidas. Nada é migrado nem apagado.
- Limites: vale o HEAD (commit em outro ramo não conta), mesmo dia não é cobrado, mudança sem commit não aparece; se o git
  recusar a pasta ou passar do prazo (0,5 s no hook), o aviso é omitido.

**Para o dono, no dia a dia**
- Resposta curta: a primeira linha é o resultado. Depois vem só o que pede decisão sua, com a recomendada marcada. O detalhe vai
  para um arquivo e a resposta dá o caminho. Risco crítico nunca fica de fora.
- Pergunta de ok: antes do botão, o resumo termina com "Recomendo aprovar" ou "Recomendo não aprovar" e o motivo.
- Modos, ligados por uma frase: "modo reunião" (só opina, nada muda), "modo novo" (funcionalidade nova, com plano antes),
  "modo dev" (execução) e "modo debug" (causa antes da correção). Sai com "sair do modo". Skill nova `modos`.
- Menu de início: conversa que começa sem destino recebe quatro botões (desenvolvimento novo; correção ou debug; suporte ou
  infraestrutura; ideia ou estudo). Suporte ou infraestrutura e ideia ou estudo abrem mais dois botões. Cada caminho abre o modo
  certo e é conduzido passo a passo. São quatro botões porque a ferramenta de perguntas aceita até quatro opções.
- Caixa de ideias com análise sob demanda (skill nova `caixa-de-ideias`): cada ideia recebe "pode", "ajuste" ou "não pode",
  com o motivo; o que sai da caixa vai para um arquivo à parte, e nada é apagado. A triagem deixa de esperar a semana.
- Agente novo por entrevista (skill nova `novo-agente`): quatro perguntas por botão (acesso, peso do trabalho, quem confere,
  onde vale), rascunho em `docs/agentes/` e instalação só com o botão `Ok: agente`.
- Menos pergunta à toa: o time pergunta no que a segurança exige, no planejamento ou quando duas leituras mudam o trabalho; no
  resto segue o recomendado e conta no fim. Mensagem no meio do trabalho: pergunta é respondida na hora, ajuste vai para o
  agente que está rodando, ideia nova vai para a caixa de ideias.

**Time**
- Modelo de cada agente, sem mudança em relação à 4.1: analista, arquiteto e revisor-seg em `opus`; dev, qa e devops em
  `sonnet`; investigador em `haiku`; o fiscal, novo, em `sonnet`. Todo agente declara também o esforço. Um teste segura a
  troca sem querer.
- Regra de modelo e esforço por tarefa em `kit/MODELOS.md`, com a fonte: documentação do Claude Code, páginas
  code.claude.com/docs/en/model-config e code.claude.com/docs/en/sub-agents, lidas em 25/12/2026. Preço por modelo não entra:
  não foi conferido.
- Tarefa grande é dividida em partes com entrega própria, e o agente devolve relatório parcial com commit. Motivo medido: em
  tarefa grande, agente em modelo menor bateu o limite de turnos sem terminar.
- Agente novo `fiscal`, só leitura: com dois ou mais agentes rodando, lista quem está ativo, confere que nenhum tocou
  produção ou banco real nem fez ação destrutiva, confere os backups e grava um relatório curto.
- `qa`: suíte completa uma vez, como prova final; na segunda rodada, só o corrigido. Falha que já existia só reprova se for da
  parte mexida ou se a mudança a piorou. Dispensa do `qa` só em staging, registrada pelo dono (botão `Ok: sem QA`), com o
  relato dizendo "não validado"; produção, dinheiro, acesso e dado real nunca dispensam.
- Suporte (chamado, máquina ou rede do cliente): só leitura até achar a causa.

**Princípios novos**
- Menor superfície de ataque: antes de propor ou instalar algo que o servidor tenha de manter, comparar com a alternativa
  gerenciada e gratuita (Cloudflare, Google e afins); só fica no servidor o que não tiver. Entra no núcleo, no `arquiteto`,
  no `analista`, no `devops` (sem a comparação, devolve) e nas skills `ficha-ferramenta` e `registro-de-sistema`.
- Identidade única: todos os sistemas do mesmo dono usam o mesmo botão, menu e tokens (cor, fonte, espaço). A skill `frontend`
  manda ler o guia de design comum, `skills/frontend/guia-design.md`, que nasce com as seções e o conteúdo "a definir": quem
  preenche é o dono, com o agente de visual. Guia preenchido ou mudado no `~/.claude` não é substituído pelo instalador. Desvio do guia só com motivo escrito em `docs/design.md` do projeto; o `qa` reprova sem ele.
  A lista de marcas de "cara de IA" cresceu (fileira de cartões iguais, três cartões com ícone, quatro números grandes no topo).
- Manual da máquina: antes de propor software para o servidor, o time lê `~/docs/maquina/` (`TEM_OU_NAO_TEM.md` e
  `REGRA_PARA_O_KIT.md`), se existir. O kit só aponta para a pasta; o manual é de cada máquina e não vem no kit.
- Sistema novo é desenhado para web, Android e Apple desde o início: regra e dados numa API só, tela por plataforma.
- Teste com função: cada teste novo cobre um risco real da mudança; sem bateria repetida e sem teste que nunca falharia. O `qa`
  aponta teste sem função para tirar.
- Fato conferido: versão, preço, lei e API vêm da fonte oficial, com endereço e data; sem conferir, o texto diz "não verificado".

**Correções e limpeza**
- `projeto-citado` mandava usar `kit anotar`, comando que não existe. Agora diz para responder sem trocar de pasta.
- Skills `incidente` e `registro-de-sistema` sem nome de ferramenta ou de máquina específica; `ficha-ferramenta` sem o limite
  de agentes que ninguém explicava.
- Núcleo reorganizado e ainda abaixo de 6 KB: saíram a lista de skills por fase e a seção de modos (foram para a skill `modos`),
  a regra de texto de tela (skill `desenvolvimento`) e a triagem da caixa de ideias (skill `planejamento`).

**Sugestão de próxima mensagem (texto cinza na caixa de digitar)**
É recurso do Claude Code ("prompt suggestions"), não do kit: o instalador não grava essa opção e nenhum hook mexe nela. A
documentação diz que ela some na primeira sessão depois de instalar ou atualizar o Claude Code, com a conta perto do limite
de uso, no modo de plano, depois de resposta com erro e depois de várias sugestões sem uso. Liga e desliga em `/config`, com
`promptSuggestionEnabled` no `settings.json` ou com a variável `CLAUDE_CODE_ENABLE_PROMPT_SUGGESTION`. Fonte:
code.claude.com/docs/en/interactive-mode, lida em 25/12/2026. A página não cita o aplicativo de celular: nele, não conferido.

**Instalar e voltar** (nada é aplicado sem o ok do dono)
- Ver o que mudaria, sem mudar nada: `python3 instalar.py --canal v4`
- Instalar: `python3 instalar.py --canal v4 --aplicar` (faz backup antes, em `~/.claude/backups/kit-AAAAMMDD-HHMMSS/`)
- Voltar: `python3 instalar.py --voltar` mostra o que seria desfeito; `python3 instalar.py --voltar --aplicar` desfaz.
- Depois de instalar, abra uma conversa nova: agentes e skills novos só valem em sessão nova.

**Limites conhecidos**
- O guia de design ainda não tem valores: até o dono preencher, vale a identidade que cada projeto já tem.
- Os modos e o menu são regra de texto, sem hook: depois de compactar a conversa, o modo precisa ser dito de novo.
- O limite de quatro opções por pergunta não está na página pública da ferramenta: é o que a ferramenta aceita hoje.
- O `fiscal` lê as transcrições dos agentes; o caminho delas é o que foi visto no Claude Code atual e pode mudar de versão.
- Ficam para a próxima versão: comandos de retomar, começar, anotar e buscar, o menu e `~/docs` como projeto.
- Não testado em Windows real.

## 4.1
Retomada com diário por projeto, menos aviso repetido e proteção melhor de senha. Ficam para a próxima versão: comandos de
retomar e começar, anotar e buscar, o menu e `~/docs` como projeto.
- Hook novo `registro`: grava no diário do projeto o que mudou, com filtro de segredo e giro em 256 KB. Se o git demorar
  mais de 0,5 s, desiste sem segurar a sessão.
- `kit apelido`: dá um apelido ao projeto; apelido único decide qual é. Versões e cópias de trabalho não se confundem mais.
- `projeto-citado` ignora texto que não é do dono, entrega linha curta e avisa quando o assunto é de outro projeto.
- `botao-ok`: o clique em `Aprovar` grava mesmo quando a tela devolve os campos em ordem diferente da pergunta. Pergunta
  `Ok:` fora do formato é negada antes de aparecer, com o que ajustar; `Aprovar` com observação não vale como ok.
- `aviso-risco`: comando com senha, token ou chave reconhecida sai inteiro do registro; registro e estado só para o usuário
  (0600). `rm` e `sudo` comuns avisam uma vez por sessão a cada 60 min; pergunta e negação continuam sempre. `/usr/bin/sudo` vale como `sudo`.
- `guarda-docs` nega senha, token e `*_KEY` com valor em `docs/`; chave de índice ou pública, nome sem valor e modelo passam.
  O aviso de 12 KB sai uma vez por arquivo e sessão. Texto grande não trava mais.
- `guarda-producao` não confunde `->` e comparação entre aspas com gravação em arquivo.
- Time: `dev` e `devops` com lista de ferramentas; `revisor-seg` sempre que tocar servidor; `qa` por categoria; teste do banco
  na skill `texto-interface`.
- Limites conhecidos: não testado em Windows real; `*_KEY` com caminho de arquivo (ex.: `SSH_KEY`) também é negado; `OK:` em
  maiúsculas não é reconhecido como pergunta de ok.

## 4.0
Versão definitiva: os hooks pedem consentimento na tela em vez de travar, e o dono não precisa do terminal.
- `aviso-risco` com 3 respostas: o arriscado **pergunta** (botões), ler segredo é **negado com o caminho seguro** e o que
  não tem volta (formatar, apagar sistema, zerar banco, mandar `.env` pela rede) é **negado sempre**. Antes, tudo era negado.
  A pergunta cita todos os riscos do comando e o que se perde. Sem ninguém para responder, a pergunta vira negação.
- Copiar `.env` para a tela ou outra máquina, ou copiar e usar a cópia no mesmo comando, é negado como leitura. `DELETE` sem
  `WHERE` e `rsync --delete` em pasta de sistema são negados sempre (staging e pasta dentro da sua home: pergunta). `instalar.py --aplicar` passa a perguntar.
- `guarda-fluxo` pergunta em commit e push no main (antes negava) e cita o envio primeiro. Heredoc que só grava um
  `.md` ou `.txt` não conta mais como comando.
- `guarda-docs` pergunta em dado pessoal (pode ser o contato público da empresa); segredo, mesmo curto junto de
  dado pessoal, continua negado.
- `botao-ok` registra o ok também fora de um projeto, em `~/docs/aprovacoes.md`; o `devops` aceita essa linha para
  trabalho da máquina, com `[máquina: <pasta>]`, uma vez e no dia dela.
- Comando novo `kit env <arquivo .env>`: mostra as chaves sem mostrar senha; valor fora do formato esperado fica oculto.
- `kit-atualizar` atende também por fala ("atualiza o kit"), com os mesmos dois pedidos de ok, e baixa só o commit mostrado.
- README instala pelo `main`. Limite conhecido: não testado em Windows real.

## 4.0-beta.10
Botão registra (branch `v4`, em teste): o dono aprova na tela e não digita nada no terminal.
- Hook novo `botao-ok` (PreToolUse e PostToolUse do `AskUserQuestion`): pergunta com `header` `Ok: <ação>`, escolha
  única, só as opções `Aprovar` (sem prévia) e `Não aprovar`, e resposta `Aprovar` grava em `docs/aprovacoes.md` a linha
  `data | ação | [projeto] pergunta (Aprovar: descrição) | "ok <dono>" | botão`.
- Nega a pergunta que chega com `answers` ou `annotations` preenchidos; nunca grava em subagente, texto livre, outra
  opção, "Aprovar" com observação ou diálogo que fechou sozinho.
- `aviso-risco` nega rodar o `botao-ok` pelo shell (citar o nome em commit, `grep`, `git diff` e teste passa). A proteção do `aprovacoes.md` contra Edit, Write e shell não muda.
- `devops` e núcleo aceitam e explicam a linha com `botão`. Limites em `settings.md`, item 14.

## 4.0-beta.9
Rodada 9 (branch `v4`, em teste): faxina. Menos aviso repetido e menos peça.
- Saem a linha de roteiro (`[rota]`), o contador, o aviso de contexto e o freio de pausa (com o `seguir:`). Os arquivos
  ficam em `arquivo/` na fonte. No computador, o `--aplicar` guarda o instalado no backup e tira as linhas dos hooks do
  `settings.json`; `--voltar --aplicar` devolve tudo. O comando antigo `/kit-enviar` também vai para o backup.
- Passo manual (o instalador só avisa): `CLAUDE_CODE_IDLE_COMPACT_MIN_TOKENS=100000` no `env` do `settings.json`, para a
  compactação nativa agir depois de uma pausa longa (README).
- `situacao-em-dia`: cada aviso 1 vez por sessão; ESTADO antigo sugere `kit migrar <pasta>` ou `docs/arquivo/`.
- `decisoes-pendentes` entra no kit e mostra só o vermelho; ele e `reinjetar_estado` não agem dentro de subagente.
- O mesmo hook mostra as revisões vencidas de `~/docs/REVISOES.md` (uma por linha: `AAAA-MM-DD | o que medir`).
- Os 7 agentes param em 100 turnos (`maxTurns`).
- `aviso-risco`: `grep`/`rg` que só procura o nome `.env` passa em comando único cujo resultado só vai para a tela
  (antes, pelo cano, só `ls` ou `git ls-files`; depois, só `head`, `wc` ou `sort`; sem link nem hard link).
- `aviso-risco` passa a bloquear caminhos que escapavam: `curl file:` (também com `%xx`, chaves ou link), redireção
  (`cat<.env`, `dd if=.env`), curinga (`cat .e*`), link para o `.env` e `git show <ref>:.env`.
- `cp .env.<ambiente de teste> .env` continua bloqueado (a liberação que estava em teste foi retirada: dava para desviar).

## 4.0-beta.8
Rodada 8 (branch `v4`, em teste): tela e texto sem "cara de IA" e um fluxo com menos pedido de ok à toa.
- Skill `frontend` reescrita: plano visual de 5 linhas antes de codar (paleta de 4 a 6 cores em hexadecimal, tipografia, layout,
  1 elemento marcante, conferência contra "cara de IA"), lista de marcas de IA a evitar, captura em 390 e 1280 px que
  REPROVA rolagem horizontal, texto cortado com "…" e alvo de toque menor que 44 px, e quadro largo que rola dentro do
  próprio quadro com a 1ª coluna fixa. Cita o plugin `frontend-design` (Anthropic) e as `web-design-guidelines` (Vercel) como "se instalada, leia".
- Skill nova `texto-interface` (+ `proibidos.txt` para o `grep -niEf` do qa): rótulo é substantivo, botão é um verbo igual no
  fluxo, termo exato, `13:00 → 14:00`, erro em 1 frase; proíbe instrução de como o sistema funciona, promessa sem medida,
  diminutivo, exclamação e legenda pequena à toa. Lista única dos textos públicos em `docs/textos-ui.md`, validada pelo `analista`.
- `dev` entrega plano visual, `kit shot` em 390 e 1280 e a lista de textos; `qa` ganha o item obrigatório "tela e texto"
  (reprova se falhar); `analista` valida `docs/textos-ui.md` antes do staging.
- Comando `kit shot <url> [largura] [saida.png]`: captura com o chromium (protocolo de depuração por pipe, sem biblioteca)
  e mede rolagem lateral, texto cortado e alvo de toque. Sem chromium, diz como instalar (saída 3). Sem `saida.png`, grava em `~/.claude/state/shots/` (nunca na pasta do projeto). Documentado em `kit/COMANDOS.md`.
- Fluidez: ok durável em `docs/aprovacoes.md` (`data | ação | alvo | "ok <dono>"`), regra no núcleo e no `devops` (o `devops` continua o
  único que publica e só vale a linha completa ou o dono confirmando a ele; o ok citado pelo gerente ou por outro agente não basta).
  O agente não grava esse arquivo (guarda-docs pede ok, mesmo com `docs/./aprovacoes.md`; shell bloqueado). Limite conhecido: o shell
  pode contornar o guarda; por isso o `devops` só confia na linha com data, ação e alvo.
- `aviso-risco`: `.env` só citado como endereço (em `curl`, `wget` ou `test`) ou `grep` de chave sem segredo passam; ler `.env` de verdade e gravar `.env` de
  produção continuam bloqueados (fechado também o `curl ... @.env` e o `grep -E "A|B" .env` com `|` entre aspas); criar
  `.env.staging` e afins só em `~/dev/<projeto>`, sem imprimir valores. Aviso de `sudo` uma vez por sessão (60 min).
- Staging sem pergunta: `guarda-producao` libera a pasta `<proj>-staging` (ou nomes em `"staging"` do config), e
  `systemctl restart` de unidade `-staging` não avisa (nginx continua avisando, mesmo `nginx-staging`; `reload` passa). Produção, DNS, firewall, SSH, senha, apagar e dinheiro continuam pedindo.
- Correções da revisão do `qa`: o `grep` de chave sem segredo só passa se o `.env` for argumento de arquivo do próprio `grep`
  (`$(`, crase, `<(` e `>(` no trecho bloqueiam), a chave casa exata (não prefixo nem comentário) e `APP_URL` só sem usuário/senha na
  URL; `tee ... >/dev/null.txt` não vale como `/dev/null`. `guarda-producao` resolve caminho relativo e `cd` relativo contra o cwd
  (`cd ../app && touch a` a partir de staging pergunta). `kit shot` só abre `http://localhost`, `127.0.0.1`, host de staging
  (`<nome>-staging.<domínio>` com o domínio em `"staging_dominios"` do config, ou host exato em `"staging"`) e arquivo da pasta do projeto
  atual que não seja `.env*`; `--no-sandbox` só como root, em contêiner ou com `KIT_SEM_SANDBOX=1`.
- 2ª rodada do `qa`: `guarda-producao` trata quebra de linha como separador, aceita prefixos (`env`, `time`, `nohup`, `sudo -u x`,
  `VAR=1`, caminho do binário) e reconhece `find -delete`, `find -exec rm/mv/...` e `dd of=`. `kit shot` recusa `\` e `@` no endereço
  (`http://user:pw@localhost`, `http://x:1\\@localhost/`) e só grava `*.png` em `~/.claude/state/shots` ou na pasta do projeto atual, sem
  sobrescrever arquivo que não seja PNG. `guarda-docs` também segue link (`docs/atalho.md` para `aprovacoes.md`) e o `aviso-risco`
  enxerga `docs/./aprovacoes.md`, `docs//aprovacoes.md` e `docs/x/../aprovacoes.md`. O shell continua não sendo coberto por inteiro.
- 3ª rodada do `qa`: `guarda-producao` também reconhece prefixos com argumento (`timeout 5`, `timeout -s KILL 5`, `nice -n 5`,
  `stdbuf -o0`, `ionice -c 2`) e comando dentro de crase, `$(...)`, `sh|bash|zsh -c '...'` e `eval` (o texto de dentro é avaliado de novo,
  com o `cd` já feito). Aspas soltas (`grep "rm" arquivo`) continuam sem perguntar.
- `kit_rota`: pedido com verbo claro e objeto não vira "dúbio, pergunte" nem "destrutivo, não aja"; só palavra realmente
  destrutiva (apagar, truncar, drop, reset --hard, rm -rf, migrate:fresh) ou objeto ausente.
- `settings.md`: lista de leitura segura sugerida para `permissions.allow` (o instalador não a grava).
- Testes novos: `test_rota.py`, `test_beta8_hooks.py`, `test_beta8_textos.py`, `test_shot.py`.

## 4.0-beta.7
Rodada 7 (branch `v4`, em teste). Nada deste pacote foi testado em Windows real (lógica do Windows validada por simulação).
- `preparar.py` (menu interativo estilo `massgrave.dev` + assistente SSH): em terminal interativo sem flags, abre menu com setas ↑/↓ e teclas numéricas (`curses` no Linux/macOS, `msvcrt` no Windows e fallback textual) exibindo status em tempo real de ferramentas, logins, `PATH` e atalho curto `kit-preparar`. `--simular` e `--nao-interativo` seguem sem efeitos colaterais.
- Assistente de logins via SSH (`--logins` ou opção `[2]`): passo a passo guiado que aguarda `ENTER` (ou `p` para pular / `q` para sair) entre cada serviço (`claude`, `agy login --no-browser`, `sudo tailscale up` com confirmação `s/N`, `gh auth login` e `rclone config` com lembrete de túnel SSH), nunca capturando senhas ou tokens.
- Correções de validação em ambiente real (VM Linux sem `pclmul` e `~/.local/bin` fora do `PATH`):
  - Detecção de saúde (`verificar_binario_saude`) e teste pós-instalação do `agy`, diagnosticando falha de CPU sem `pclmul` (SIGILL em VMs Proxmox VE/KVM) e permitindo reinstalação direta via submenu `[3]` ou `--reinstalar`.
  - Resolução de binários em `~/.local/bin` fora do `PATH`, com ajuste opcional (`s/N`) no `~/.bashrc` / `~/.profile` (com backup `.bak-*` e anti-symlink) e atalho curto `~/.local/bin/kit-preparar`.
  - `preparar.sh` e módulo `prerequisitos` oferecem instalação guiada via `sudo apt-get` de pacotes essenciais ausentes (`git`, `curl`, `python3`, `zstd`) e `executar_modulo_backup` passa a imprimir o resumo/versões conferidas após instalar `rclone`/`rsync`.
  - Limpeza da saída dos instaladores (`tailscale` sem despejo de trace `+ ...`), tratamento de `UnicodeDecodeError` no download e checagem explícita de PowerShell ausente no Windows.

## 4.0-beta.6
Rodada 6 (branch `v4`, em teste). Nada deste pacote foi testado em Windows real (lógica do Windows validada por simulação).
- `preparar.py`, `preparar.sh` e `preparar.ps1`: preparador guiado multiplataforma para máquina limpa, com simulação por
  padrão (`--aplicar` exige ok em módulos externos/`sudo`; `--nao-interativo` só aplica localmente `prerequisitos`,
  `kit`, `gemini` e `contas` salvo uso explícito de `--aceitar-externos` e `--aceitar-sudo`).
- Módulos do preparador: checagem de pré-requisitos, instaladores oficiais de `claude` e `agy`, instalação do Kit v4
  delegada ao `instalar.py`, espelho em `~/.gemini/config/rules/kit-v4-espelho.md` (com backup `.bak-*` e recusa de
  links simbólicos), integração remota sem `root` no Linux (validação estrita de chave SSH, wrapper fixo em
  `/usr/local/sbin/<usuario>-agy`, regra mínima `/etc/sudoers.d/<usuario>` conferida com `visudo -cf` antes e depois
  com rollback imediato e registro em `CHANGELOG_INFRA.md`; no Windows apenas passo a passo orientado), Tailscale opt-in,
  checagem/instalação opt-in de `rclone`/`rsync` e conferência somente leitura de `Contas` filtrando segredos.
- Testes novos: `testes/test_preparar.py` e inclusão de `preparar.py`, `preparar.sh` e `preparar.ps1` em `RAIZ_ARQUIVOS`
  e `TestPortabilidade` em `testes/test_pacote.py`.

## 4.0-beta.5
Rodada 5 (branch `v4`, em teste). Nada deste pacote foi testado em Windows real.
- `perfil.py` e `/kit-perfil`: o perfil local (`local/perfil.md`) ganha a linha com o comando
  `claude remote-control --name "<apelido>"` (igual no Windows e no Linux) e o `perfil.py` também o mostra na proposta.
  O kit só mostra: não roda o comando, não renomeia sessão e não tem hook de título (teste varre os hooks).
- `kit pendencias`: se houver frente em andamento fora dos projetos mapeados, avisa em 1 linha ("há frentes fora de ~/dev:
  ~/docs"). Só olha dois lugares fixos (`~/docs` e a pasta atual); não varre a pasta pessoal e não muda o mapa de projetos.
- `kit conferir`: o índice de `docs/situacao.md` aceita `: ` ou ` — ` (travessão) como separador, nas frentes e nos
  documentos. Linha de `## Frentes` ou `## Documentos` fora do formato agora é apontada, com o formato esperado
  (`- nome (status): resumo` / `- caminho.md: para que serve`); só linha sem recuo conta (subitem recuado e texto livre
  não dão alarme) e a extensão do documento pode ser maiúscula. A frente que falta no índice também cita o formato. O travessão não fica mais dentro do texto do resumo.
- Percentual de uso: conferido. Nenhum hook nem texto do pacote manda mostrar percentual de contexto, janela ou semana (a
  regra "nunca mostrar" já está no núcleo e os hooks passam por `sem_pct`); já resolvido no v4. Dois testes novos seguram
  isso. O percentual de disco do `coletar.py` é de disco da máquina, outro assunto, e não mudou.
- `estado_em_dia.py` (Stop): quando a sessão não editou ESTADO mas leu ou citou um que já existe (Read ou Bash), o pedido
  é ATUALIZAR esse (Edit, sem trocar `assunto:`) e só criar arquivo novo se nenhum for do assunto (até 3 candidatos, só
  os que a sessão tocou; ESTADO que ela não tocou nunca é oferecido, pode ser de outro assunto). Sem nenhum, o pedido de
  arquivo novo continua e só lembra de atualizar o do mesmo assunto. `guarda-docs.py` segue negando Write sobre ESTADO
  existente e troca de `assunto:` (a mensagem agora diz que no mesmo assunto se atualiza com Edit).
- Testes novos: `testes/test_kit.py`, `testes/test_estado_em_dia.py`, mais casos em `test_perfil.py` e `test_pacote.py`.

## 4.0-beta.4
Rodada 4 (branch `v4`, em teste). Nada deste pacote foi testado em Windows real. Achado médio do `revisor-seg` na beta.3.
- `aviso-risco.py` (tetos): antes, valor de atribuição com mais de 200 caracteres, caminho com mais de 120, texto com mais de
  300 entre `sudo`/`env`/`time`... e o comando, ou um trecho com mais de 2000 caracteres faziam o padrão não ver o comando e
  deixavam passar sem aviso (apagar com 2100 caracteres antes das flags, `find /` com 2500 caracteres de opções, atribuição
  de 300 caracteres, caminho de 130, `sudo` com 400 caracteres, 300 caminhos antes de `/`). Agora o hook encolhe o que passou
  do teto (valor, caminho e texto entre aspas viram pedaços curtos; 8 ou mais opções seguidas viram 6) e confere de novo: se
  bloquearia, bloqueia com o motivo de verdade. O que ainda tiver um trecho com mais de 2000 caracteres depois de encolhido
  (centenas de palavras curtas seguidas) vira "revisar" (nega com texto curto: dividir ou pedir ok ao dono; vai para o log).
  Heredoc e texto entre aspas não contam: commit e echo grandes, heredoc de 10 KB e comando de até 16 KB sem trecho comprido
  continuam passando (replay de 17.753 comandos reais desta máquina: nenhuma decisão mudou).
- `aviso-risco.py` (artisan): `sail artisan`, `sail php artisan`, `docker compose exec|run <serviço> php artisan`,
  `docker-compose exec ...` e `docker exec ... php artisan` (também sem `php`) com `migrate:fresh`, `migrate:refresh` e
  `db:wipe` agora bloqueiam; antes só avisavam.
- Teste de tempo ganhou entradas de opções e palavras compridas em série (nenhuma passa de 1 s).

## 4.0-beta.3
Rodada 3 (branch `v4`, em teste). Nada deste pacote foi testado em Windows real.
- `aviso-risco.py` (tempo): comando com mais de 16 KB não passa pelas regex e vira "revisar" (nega com texto curto: dividir
  ou pedir ok ao dono; vai para o log). Abaixo disso as regex são lineares (valores e caminhos com teto, `trechos_de_texto`
  sem cópia do resto a cada aspa, padrões do mesmo prefixo conferidos juntos) e, no Linux/macOS, um alarme de 1,5 s corta
  a análise (nega com "passou do tempo"). Teste: `A=1;` x 2500 + comando perigoso em menos de 1 s; 150 KB responde rápido.
  Limite de atribuições antes do comando: de 8 para 16 (custo medido: nenhum); dentro de um comando o padrão olha até 2000
  caracteres adiante. Tudo em `settings.md`.
- `aviso-risco.py` (escrita em `~/.claude`): o aviso agora cobre caminho relativo depois de `cd`/`pushd`/`Set-Location`
  em `hooks` ou `backups`, `chmod`/`chown`/`touch`, `mv`/`rm` da pasta inteira, `$CLAUDE_CONFIG_DIR` (e `${...}`,
  `$env:`, `%...%`), `git -C ~/.claude` com checkout/stash/pull etc., `cp`/`install`/`mv -t`, `tar x ... -C` e
  `truncate`. A mensagem do `truncate` deixou de ser a de SQL (e o aviso do kit passa na frente do aviso do verbo).
- `aviso-risco.py` (falso positivo): `echo if reboot then` não bloqueia mais; `if`/`while`/`until` só valem em posição de
  comando (início, depois de `;` `&&` `||` `|` `(` `{`).
- `aviso-risco.py` (artisan): `php ./artisan`, `php /x/artisan` e `php -d x artisan` com `migrate:fresh`, `migrate:refresh`
  e `db:wipe` bloqueiam.
- `kit/coletar.py` e `kit/perfil.py`: no Windows `netstat`, `sc`, `schtasks`, `nltest`, `hostname` e `powershell` rodam por
  caminho completo em `%SystemRoot%\System32` (a partir do ambiente), sem procurar na pasta atual; `git`/`claude`/`docker`
  só em pastas absolutas do PATH. Teste com `.bat`/`.cmd` plantado na pasta atual.
- `kit/coletar.py`: portas efêmeras (32768 ou mais no Linux, 49152 ou mais no Windows) não contam como "mudou".
- `instalar.py`: `--voltar` sem pasta só considera `kit-AAAAMMDD-HHMMSS` válido e confere link também em `arquivos/` e
  `novos/`; teste da mensagem "mudou depois da instalação" do `settings.json` na simulação.
- Negação de leitura de `.env` também para `.env.bak`, `.backup`, `.old`, `.ci` e `.live`; `settings.md` diz que a lista
  não é uma barreira completa.

## 4.0-beta.2
Rodada 2 (branch `v4`, em teste). Nada deste pacote foi testado em Windows real.
- `aviso-risco.py`: prefixos que antes derrubavam o bloqueio agora valem como se não existissem: `X=1 cmd`, `\cmd`,
  `!`, `builtin`, `if`/`while`/`until` e, no PowerShell, `$x = cmd` / `[void]`. Novo aviso (nunca bloqueio) quando
  Bash ou PowerShell ESCREVE em `~/.claude` (`settings*.json`, `hooks/`, `backups/`): `sed -i`, `tee`, `cp`/`mv`,
  `jq >`, `json.dump`, `Set-Content`, `Out-File` etc.; só ler continua livre.
- `instalar.py`: `--voltar <pasta>` só aceita `backups/kit-AAAAMMDD-HHMMSS` dentro do destino (sem link); a simulação
  mostra o diff do `settings.json` e dos hooks e imprime o comando com a pasta exata; `restaurar` recusa link em qualquer
  ponto e usa o manifesto já validado (não lê o arquivo de novo); o comando do hook leva aspas SEMPRE; destino com
  ponto/espaço no fim ou `:` é recusado (regra do Windows); negações de leitura também para `.env.staging`, `.env.test`,
  `.env.prod`, `.env.dev`, `.env.stage`, `.env.homolog` e `.env.*.local` (o `.env.example` continua legível).
  Teste novo: arquivo que o dono mudou depois da instalação vai para `novos/` na volta.
- `kit_versao_aviso.py`: README explica a consulta ao GitHub (a cada 12 h) e a chave para desligar:
  `KIT_AVISO_VERSAO=0` ou arquivo `~/.claude/local/sem-aviso`.
- `perfil.py`: filtro de segredo também para chave, credencial, pass/pwd, e-mail, telefone e CPF; não grava mais o nome
  de usuário (e o operador padrão passa a ser "o dono"), nem o domínio (só "sim"/"não" no Windows), e o nome da máquina
  fica só no primeiro pedaço. Windows sem CIM/WMI: versão do sistema por `sys.getwindowsversion()`, domínio por .NET;
  `netstat`/`sc`/`schtasks` decodificados como cp850 (OEM) e PowerShell em UTF-8. A linha de `rules/maquina.md` manda
  ler `local/estado-maquina.md` antes de explorar.
- NOVO `kit/coletar.py` e skill `/kit-coletar`: coletor sem IA, só leitura; `--atualizar` grava um resumo de até 40
  linhas em `~/.claude/local/estado-maquina.md` (serviços, portas, tarefas, disco, versões e o que mudou desde a coleta
  anterior). O kit NÃO instala agendamento: o README mostra como o dono agenda (cron / Tarefa Agendada).

## 4.0-beta.1
Primeira versão do pacote 4.0 (branch `v4`, em teste).
- `instalar.py`: simula por padrão, `--aplicar`, backup, `--voltar`, trava de hash de `rules/` e `local/`, teste dos
  hooks, hooks acrescentados sem duplicar. Lista fechada em `MANIFESTO.txt`.
- Núcleo portátil: `CLAUDE.md` sem a parte da máquina (vai para `rules/maquina.md` pelo `/kit-perfil`).
- `perfil.py` e skill `/kit-perfil`: perfil local da máquina, só leitura, grava só com ok.
- `kit_versao_aviso.py` e skill `/kit-atualizar`: aviso de versão nova sem atrasar a abertura da sessão.
- Windows: hooks chamados direto pelo Python (sem shell Unix), `aviso-risco` cobre PowerShell e CMD.
  Não testado em Windows real.
- Freio de contexto com padrão de 55 min e 100.000 tokens (sem variável de ambiente na linha do hook).
- Correções da revisão (ainda antes da primeira publicação):
  - `kit_versao_aviso.py`: a busca de versão tem prazo TOTAL de 3 s (também contra servidor que manda 1 byte por
    segundo) e o cache é marcado antes da rede, para a sessão seguinte não disparar outro processo.
  - `aviso-risco.py`: mais casos reais cobertos (Linux e PowerShell, AD/domínio) e menos falso bloqueio: só vale
    o comando em posição de comando, não texto de `echo`, `grep`, mensagem de commit ou heredoc. Não é proteção
    contra injeção ou contra quem quer burlar; é rede de segurança contra o erro comum.
  - `instalar.py`: recusa pasta-pai que seja link; confere também `memory/` na trava de hash; `--voltar` só simula
    (`--voltar --aplicar` desfaz) e confere o manifesto do backup, o hash e o modo dos arquivos; não substitui
    `CLAUDE.md` que não seja do kit; trava contra duas instalações ao mesmo tempo; acrescenta negações de leitura
    de `.env` e `~/.ssh` em `permissions.deny`.
  - `guarda-docs.py`: pede ok do dono para editar `settings.json` e hooks instalados.
  - `/kit-atualizar`: baixa (`fetch`), mostra o que muda e só roda o instalador depois do ok.
