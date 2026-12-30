# Comandos do kit

Modelo e esforço de cada agente, e como dividir tarefa grande: `MODELOS.md`, nesta pasta. Modos de trabalho: skill `modos`.

Você não precisa digitar nada: fale do projeto pelo nome ("como está o meuprojeto?") e o Claude usa isto sozinho.
A tabela serve para conferir o que ele está fazendo, ou para rodar na mão se quiser.

Como rodar: `python3 ~/.claude/kit/kit.py <comando>`. Atalho opcional no terminal:
`alias kit='python3 ~/.claude/kit/kit.py'` (no `~/.bashrc`), e aí basta `kit <comando>`.

| Comando | Para que serve | Exemplo |
|---|---|---|
| `kit onde <nome>` | Onde fica o projeto (dev, produção, site), situação e onde está o que falta. Avisa em 1 linha se a anotação está desatualizada | `kit onde meuprojeto` |
| `kit projetos` | Mapa de todos os projetos desta máquina; avisa apelido repetido | `kit projetos` |
| `kit pendencias` | O que falta em cada frente em andamento, uma linha por frente. Se houver frente em andamento fora dos projetos mapeados (só confere `~/docs` e a pasta atual), avisa em 1 linha: "há frentes fora de ~/dev: <caminho>". Uma linha de aviso por projeto com anotação desatualizada | `kit pendencias` |
| `kit conferir` | Confere os arquivos de situação: campos, tamanho, frente renomeada, documento novo sem registro. No índice, aceita `: ` ou ` — ` (travessão) depois de `- nome (status)` e de `- caminho.md`; linha fora disso aparece com o formato esperado. Lista as anotações vencidas: commit (HEAD, na produção configurada ou no dev) com data posterior ao `atualizado:` mais novo do índice e das frentes. Só lê; nada é migrado | `kit conferir` |
| `kit iniciar` | Cria `docs/situacao.md` no projeto da pasta atual (não sobrescreve) | `kit iniciar` |
| `kit apelido <projeto> "<palavra>"` | Acrescenta um apelido no `apelidos:` de `docs/situacao.md` (sem repetir). Recusa palavra com menos de 3 letras e palavra comum sozinha (ponto, card, fila, home, v2, central...); "central do bairro" vale. Se outro projeto já usa o apelido, grava e avisa que agora serve para dois | `kit apelido meuprojeto "meu app"` |
| `kit frente <nome>` | Cria `docs/frentes/<nome>.md` e põe no índice | `kit frente login "refazer a tela de login"` |
| `kit concluir <nome>` | Frente terminada: arquiva e grava uma linha em `docs/historico.md` | `kit concluir login` |
| `kit shot <url> [largura] [saida.png]` | Captura a tela com o chromium (largura padrão 390; compare também 1280) e mede: **reprova** (saída 1) se a página tiver rolagem lateral, texto cortado com "…" ou alvo de toque menor que 44 px (esta última só até 768 px de largura). Saída 2 uso errado, 3 sem chromium ou captura falhou. Sem o pipe de depuração do chromium, só captura e avisa "MEDIDA: indisponível". `<url>` só aceita `http://localhost`, `127.0.0.1`, domínio de staging (veja abaixo) ou arquivo da pasta do projeto atual (nunca `.env*`); o resto sai com 2 e a explicação | `kit shot https://reservas-staging.exemplo.test/ 390` |
| `kit area criar <projeto> <assunto>` | Cria uma pasta de teste nova `~/testes/<projeto>/<AAAAMMDD>-<assunto>` (a seguinte do mesmo dia ganha `+2`, `+3`) e imprime o caminho (com `/`, também no Windows) | `kit area criar meuapp qa` |
| `kit area listar` | Áreas abertas, com tamanho e dias sem mudança; marca as de mais de 7 dias | `kit area listar` |
| `kit area fechar <projeto> <nome da pasta>` | Apaga a pasta criada. Aceita só o assunto quando há uma única dele; com mais de uma, recusa e lista os nomes. Sai 1 se algo não pôde ser apagado | `kit area fechar meuapp 20260101-qa` |
| `kit env <arquivo .env>` | Lista as chaves de um `.env` sem mostrar senha: só configuração comum com a cara esperada (`APP_ENV`, `APP_URL`, `DB_HOST`...) aparece com valor; o resto sai como `(preenchida)` ou `(vazia)`. Num valor de várias linhas ele para e oculta o restante | `kit env ~/dev/meuprojeto/.env` |
| `kit migrar` | Mostra como os `ESTADO_*.md` antigos virariam frentes; com `--aplicar`, cria (não apaga nada) | `kit migrar --aplicar` |

### Captura de tela (`kit shot`)
Usa o `chromium` do PATH ou `/usr/bin/chromium` (ou o que estiver em `KIT_CHROMIUM`), com `--headless`. O `--no-sandbox` só entra se o comando rodar como root, em contêiner ou com `KIT_SEM_SANDBOX=1` (kernel sem user namespace); fora disso o chromium usa o sandbox dele. Sem
chromium, o comando diz como instalar (`sudo apt install chromium`) e sai com 3; aí confira a tela à mão em 390 e 1280 px.
A imagem sai com a página inteira (até 8000 px de altura), na largura pedida. Sem `saida.png`, grava em `~/.claude/state/shots/shot-<largura>.png` (nunca na pasta do projeto) e mostra o caminho. As skills `frontend` e `texto-interface` e o `qa` usam este comando.
A imagem só vai para `*.png` dentro de `~/.claude/state/shots`, da área de teste (`~/testes`) ou da pasta do projeto atual e nunca por cima de arquivo que não seja PNG; endereço com `\` ou `@` antes do host é recusado. Endereços aceitos: `http://localhost`, `http://127.0.0.1`, `https://<nome>-staging.<domínio>` com o domínio em `"staging_dominios"` do `~/.config/kit/config.json` (ex.: `["exemplo.test"]`), host exato listado em `"staging"` (entrada com ponto) e arquivo dentro da pasta onde você roda o comando. Produção e sites de terceiros ficam de fora de propósito (a captura abre a página de verdade).
A página de staging pode demorar a abrir em máquina sem internet (o chromium espera a rede): o comando espera até 90 s.

### Área de teste (`kit area`)
Cópia de projeto, banco de teste, perfil de navegador e foto de tela vão para `~/testes` (no disco), não para o `/tmp`. Quem criou fecha ao terminar; sobra com mais de 7 dias é mostrada ao dono. Nada é apagado sozinho.
`fechar` não pede ok e não sai de `~/testes`: o nome só aceita letras, números, `.`, `_` e `-`; atalho (link ou junção do Windows) e ponto de montagem não são percorridos (do atalho que está dentro da área sai só o link); se `~/testes`, a pasta do projeto ou a própria área for atalho, ele avisa e não mexe. Arquivo somente leitura (como os do `.git`) é liberado e apagado; o que estiver em uso ou for de outro usuário fica, é listado e sai com 1 (rode de novo depois).
Agente só leitura grava em `~/testes` (e só enquanto ela não for atalho). O `kit shot` aceita como destino um `.png` dentro dela. Backup não vai para lá.

## Estado da máquina (sem IA)
`python3 ~/.claude/kit/coletar.py` mostra serviços, portas, disco, tarefas agendadas e versões; com `--atualizar` grava
`~/.claude/local/estado-maquina.md` (até 40 linhas, com o que mudou desde a coleta anterior). No Claude: `/kit-coletar`.
O kit não agenda a coleta; veja o README (agendar exige o ok do dono da máquina).

## Onde fica o estado de cada projeto
```
<projeto>/docs/situacao.md            índice: o que é o projeto, apelidos, frentes, documentos (até 40 linhas)
<projeto>/docs/frentes/<nome>.md      uma frente de trabalho: Objetivo, Feito, Falta, Decisões, Em aberto (até 80 linhas)
<projeto>/docs/frentes/arquivo/       frentes concluídas
<projeto>/docs/historico.md           uma linha por frente concluída
<projeto>/docs/requisitos.md          regras do produto (quem escreve é o analista)
<projeto>/docs/plano-<nome>.md        plano aprovado de uma frente
```
O nome do projeto é o nome da pasta, e o da frente é o nome do arquivo. O texto de dentro nunca muda a identidade.
Apelidos (`apelidos:` no cabeçalho) são outros jeitos de chamar: "fila card", "cartões da fila". Cópia de trabalho do git (`.git` é arquivo) só atende pelo próprio nome. Dois clones do mesmo repositório aparecem na linha como "mesmo repositório: <outro>" (o endereço nunca é mostrado).

## Configuração (uma vez por máquina)
`~/.config/kit/config.json`, criado na instalação com as suas respostas:
```json
{"dev": "~/dev", "prod": "/var/www", "extras": []}
```
`dev`: pasta com um projeto por subpasta. `prod`: pasta-mãe dos sites em produção (`""` se não houver).
`extras`: outras pastas de projeto. O site (domínio) é lido do nginx sozinho.
`diario_pedido_texto`: `true` grava até 160 caracteres do pedido no diário; sem a chave, só o evento (sem texto).

## Automático (hooks)
- `botao-ok`: o Claude pergunta `Ok: <ação>` e você clica em `Aprovar`; o ok fica registrado em
  `docs/aprovacoes.md` do projeto (ou em `~/docs/aprovacoes.md`, fora de um projeto), sem digitar nada. O nome na linha é a chave `"dono"` do `config.json`.
- `aviso-risco`: comando arriscado aparece como pergunta, com botões para aprovar ou negar. O que não tem volta (formatar,
  zerar banco) é negado sempre; ler senha é negado e o Claude usa o `kit env`.
- `guarda-fluxo`: commit ou push direto no main pergunta antes.
- `guarda-producao`: comando ou edição que grava na pasta de produção pergunta ao dono antes. Ler e
  publicar pelo `deploy.sh` passam. O kit também não grava `docs/` na produção (`migrar`, `iniciar`, `frente`).
- `projeto-citado`: você citou um projeto, ele acrescenta uma linha com pastas, situação e onde está o Falta.
- `registro`: depois de editar arquivo ou rodar comando num projeto de desenvolvimento, grava no diário o que mudou
  (arquivos e total; no primeiro contato só a base). Git lento: prazo de 0,5 s no total e recuo de 5 min no projeto. No fim da sessão ou em erro de API, grava `parou` se havia trabalho aberto. `KIT_REGISTRO=0` desliga.
  O `projeto-citado` grava o `pedido` (a gravação não chama o git; o aviso de anotação desatualizada chama, com 0,5 s no total); o texto dele só entra com `"diario_pedido_texto": true` no `config.json`.
- `situacao-em-dia`: no fim da resposta, se o código mudou e a frente não, ou se um documento mudou de nome
  ou apareceu sem registro, pede ao Claude para acertar antes de encerrar. Só cobra os arquivos de situação
  mexidos agora; pendência antiga aparece no `kit conferir`.
