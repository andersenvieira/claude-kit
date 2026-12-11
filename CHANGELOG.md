# CHANGELOG

## v3.0-beta.2 — 2026-12-11 (branch v3, ajuste depois da instalação na VPS)
- Hook novo `guarda-producao`: gravar na pasta `prod` do config (Edit/Write ou Bash com rm, cp, mv, rsync, tee, >,
  sed -i, git que muda arquivo, composer, artisan que muda estado) pergunta ao dono, mesmo em bypassPermissions.
  Ler e `deploy.sh` passam. Antes, nada impunha a regra "produção não se edita".
- `kit migrar`, `iniciar`, `frente`, `concluir` e `conferir` não gravam nem cobram na produção. Antes, projeto sem
  cópia em dev caía na pasta de produção (`p["dev"] or p["prod"]`).
- `situacao-em-dia` (Stop) só cobra os arquivos de situação mexidos agora. Antes, qualquer pendência antiga do
  projeto travava o fim de toda resposta (na VPS, 27 pendências só no FILACARD). Calado na pasta de produção.
- `aviso-risco`: `grep`, `awk`, `sed`, `cut`... em `.env` também bloqueiam; `git -C <pasta> reset --hard` avisa.
- `settings.md`: regra de caminho absoluto com duas barras e deny de `.env` da produção.
Testes: produção (32 casos), situação (+6).

## v3.0-beta — 2026-12-11 (branch v3, em teste)
Kit refeito para o Claude Code puro: núcleo de 3,4 KB, time de agentes com papéis travados, perguntas com resposta
recomendada e fluxo com branch, PR e versão.
Cérebro novo, no lugar de `cerebro.py`, `mapa.py` e da injeção de 70 linhas do ESTADO no início da sessão:
- Estado por projeto em `docs/situacao.md` (índice, até 40 linhas) e uma frente por arquivo em `docs/frentes/`
  (até 80 linhas). Concluída vai para `docs/frentes/arquivo/` e uma linha em `docs/historico.md`.
- Identidade pela pasta e pelo nome do arquivo; `apelidos:` no cabeçalho. Um leitor só (`kit/kit_situacao.py`)
  com teste que recusa campo antigo ou errado.
- Hook `projeto-citado`: o pedido cita o projeto, entra uma linha (dev, produção, site, situação, linhas do Falta).
  Apelido em dois projetos: pede para escolher. Nada citado: nada entra.
- Hook `situacao-em-dia` (Stop): código mudou e a frente não, frente renomeada ou documento novo sem registro,
  pede para acertar antes de encerrar, uma vez por resposta.
- Comando único `kit` (onde, projetos, pendencias, conferir, iniciar, frente, concluir, migrar), em `COMANDOS.md`.
  `kit migrar` converte os ESTADO antigos sem apagar.
Skills com o nome das fases: `brainstorm` virou `planejamento`, `grill` virou `requisitos`, `entrega` virou
`desenvolvimento`, `debug` virou `depuracao`. `docs/REGRAS_PRODUTO.md` virou `docs/requisitos.md`. Sai o agente
`explorador` (o Claude Code já tem o Explore). `pentest-professor` só roda quando chamado pelo nome.
Testes: estrutura, guarda, hooks, aviso-risco e situação (28 casos novos).

## v2.3 — 2026-12-08
Núcleo reescrito com base em evidência e sem regras que se contradizem. Ordem nova: entender o pedido → entregar
certo e verificado → gastar pouco; economia nunca derruba qualidade. Modelo pela tarefa (forte em plano, segurança,
texto ao cliente, preço, diagnóstico e revisão; sonnet em código com plano; haiku só busca). Estilo de resposta
apoiado em estudo (memória de trabalho, recompensa imediata, noção de tempo, intenção de implementação) e marcado
como "em teste" até o usuário confirmar. Saem: regra de pessoa gramatical, "próxima ação de até 2 min" (sem estudo),
"passo N de M", "compensa?" em toda tarefa. Entra a seção Fontes (NIST/NVD, OWASP, PTAX/BCB, IPCA/IBGE, com data).
Bloco de entrega com 4 rótulos.
Também: `bin/drill.py` e `modelos/LICOES.md` (treino a partir de erros reais), `modulos/vps/hipertrofia.py` (replay de
alertas de silêncio, só leitura), retomada que injeta só o fim do ESTADO, executar/implementador com prova antes de
"pronto" e teste falhando primeiro; testes novos de drill, fiscal, grafo, hipertrofia, mapa e regras.

## v2.2 — 2026-12-06
/clear em ponto único (100k de contexto ou 60 imagens): sai o aviso de 60k e o alerta repetido a cada 20k. No ponto,
o fiscal pede uma última resposta que fecha o pedido, grava o ESTADO e termina com a linha "👉 Digite `/clear` e cole"
+ bloco só com `continuar <projeto> <assunto>` (mesmo texto no CLAUDE.md, skill e comando economia). A mensagem
seguinte fica travada e guardada (prefixo `++` ou `/` passa); só a sessão aberta pelo `/clear` recebe o pedido, uma
vez, em até 30 min — sessão paralela na mesma pasta não. Peso: núcleo ~930 tokens, repositório ~55,7 mil.
Testes: hooks 29/29 (+7), cérebro 8/8, entrevista 16/16, aviso-risco 102/102.

## v2.1.1 — 2026-11-30
aviso-risco: bloqueia leitura do arquivo de segredos .env por leitores de arquivo (cat, less, head, tail, cp, scp,
base64, xxd, strings); máscara da senha de `mysql -p` no log; erro do hook agora vai para o log (o comando continua
liberado). Exemplos de teste sem nome de produto. Testes: 102/102 (aviso-risco).

## v2.1 — 2026-11-30
Roteamento por camada, sem o usuário digitar `/model` nem `/effort`: `effort:` no frontmatter das skills (brainstorm,
debug, engenharia-segura, pentest-professor = high; executar = medium; economia = low) e dos agentes (explorador low,
mecanico medium, implementador high). Agentes novos `arquiteto` (desenho/pesquisa isolada, grava só em docs/) e
`revisor-seg` (revisão de segurança só leitura), ambos Opus/high. Prancheta: nível 3 = skill brainstorm + modo plano
(o Opus assume com a conversa inteira); agente Opus só para trabalho isolado. Regra "conferir antes de afirmar" no
núcleo. Roteador do fiscal-economia sem pedir `/model`/`/effort`. aviso-risco: `_P` pega comando em linha nova, caminho
absoluto, `then`/`do` e `sudo -u`; `rm` com alvo entre aspas; leitura de chave SSH por grep/awk/sed etc.; bloqueia
`tmux kill-*` e `pkill` em claude/tmux; regras com MULTILINE. Testes ajustados (93/93, 22/22, 8/8, 16/16).
Peso aproximado em tokens: núcleo sempre carregado (`nucleo/CLAUDE.md`) ~840 tokens (3.363 caracteres ÷ 4);
repositório completo ~52.994 tokens (211.977 caracteres ÷ 4).

## v2.0 — 2026-11-25
Entrevista do 1º uso (LEIA-PRIMEIRO 3a): a IA pergunta antes de presumir — rodada genérica (nome, fuso, aprovador,
estilo; idioma = o da conversa) e rodada conforme o uso (tipo de máquina, pasta do dev, produção, módulos/skills extras).
Respostas vão para a seção "Regras desta máquina" do CLAUDE.md local (única exceção à regra de não criá-la), para
`cerebro.py iniciar --fuso --aprovador` (opções novas, fuso validado) e, no chat do claude.ai, para o bloco "Sobre mim"
das preferências. "refaça a entrevista" a repete. Skills economia/executar: padrão `docs/cerebro/` (ESTADO/HISTORICO/
PLANO por projeto, fechado → `arquivo/`), item do "Falta" ≤700 caracteres, PLANO executado → `arquivo/`.
Teste novo: `testes/teste-kit-entrevista.py`.

## v1.9 — 2026-11-25
Cérebro no kit: `bin/cerebro*.py` (busca/vizinhos/inventário do grafo da máquina, kanban ITIL, custo de tokens, `ia`).
Padrões neutros: tudo o que é da máquina vem de `~/.config/cerebro/config.json` (`www`, `proxy_portas`, `prod_extra`,
`kit_prod`, `fuso`, `aprovador`, `painel_db` opcional). Comando novo `cerebro.py iniciar [--sim]`: detecta a pasta dos
sites pelos `root` do nginx (conf.d + sites-enabled), as portas de `proxy_pass` locais e os projetos git de `~/dev`;
mostra, pede ok, grava (com `.bak`) e monta o grafo. O grafo passa a ler também `/etc/nginx/sites-enabled`.
`testes/teste-kit-cerebro.py`: varredura contra dado da máquina (termos sensíveis numa lista local fora do kit,
`~/.config/cerebro/proibidos.txt`) + primeiro uso numa HOME vazia. Skills brainstorm/debug: `mapa.py busca` como reserva.

## v1.8 — 2026-10-25
`nucleo/CLAUDE.md` mínimo: 7.676 → 2907 caracteres (~726 tokens sempre carregados). Fica só o que vale em todo pedido
(estilo, triagem, execução, segurança); agentes, fechamento, retomada e detalhes de memória descem para as skills
`executar` e `economia` (que ganhou os itens Memória e Retomada); a lista de bloqueios fica no próprio hook `aviso-risco.py`.

## v1.7 — 2026-10-25
`bin/mapa.py`: comando `defasados` — aponta ESTADO cuja data ficou para trás do que mudou de fato (arquivos citados,
commits com as palavras do assunto, `deploy.log` em `$KIT_PROD/logs/` se definido, edições do Gemini); campo novo
`revisado:` no cabeçalho conta como conferido sem mudança. Zero token.
`skills/economia`: campos do Kanban ITIL-lite no cabeçalho do ESTADO (`tipo`, `dono`, `aprova`, `aguarda`).
Peso: núcleo 9102 chars (~2275 tok, sem mudança); repositório ~151,7k chars (~37,9k tok, +~4k chars).

## v1.6 — 2026-10-23
`hooks/aviso-risco.py`: passa a BLOQUEAR (`permissionDecision: deny`) só os catastróficos — `sudo` com
`dd/mkfs/shred/wipefs`, `rm` recursivo em `/`, `~`, `/home`, `/etc`, `/var`, `/usr`, `/opt` (flags separadas ou
longas também), `find / -delete`, `chmod -R` aberto na raiz, `migrate:fresh|refresh`, `db:wipe`. Novos avisos:
`rm -r` com flags separadas, `git clean -f`, `find -delete`, `curl | python`. Demais padrões seguem só avisando.
`nucleo/CLAUDE.md`: §2 nível 3 só para funcionalidade nova/mudança de fluxo (na dúvida 2×3, pergunta);
§6 descreve o bloqueio.
Mais bloqueios: `DROP DATABASE`, `TRUNCATE`, `DELETE` sem `WHERE`, `redis flush`, `crontab -r`, `rm -r -f` em
`/var/www`, `/var/lib/mysql`, `~/.ssh`, home e `.git`, `ufw disable|reset`, `iptables -F`, desligar o SSH, `passwd -l`,
`userdel`, `reboot|shutdown|poweroff|halt`, `rclone sync|purge|delete`, `docker system prune -a`, `docker volume rm`,
`compose down -v`, fork bomb, `chmod|chown -R /`, `mv` de diretório de sistema, `git filter-branch`, `git push --force`
na main/master, `git clean -x` (apaga ignorados como `.env`) e ler chave/credencial pelo Bash (o `deny Read` não
cobre `cat`). Só vale na posição de comando: palavra solta em grep/echo/commit não bloqueia. Cada bloqueio vai para
`~/.claude/state/aviso-risco-bloqueios.log` (segredos mascarados). `ufw status` e `iptables -L` não avisam mais.
`testes/teste-aviso-risco.sh`: 93 casos (bloqueia / avisa / passa), incluindo falsos positivos e o registro.
`testes/teste-kit-hooks.py`: 19 casos multiplataforma (cp1252/HOME isolado) integrados ao repositório.
`hooks/fiscal-economia.py`: cache do medidor OAuth ampliado para 120s e aviso em `stderr` se indisponível.
`modulos/vps/`: sanitização de saída em `sentinela-vps.py` e regra detalhada de aprovação de `cron`/serviços em `LEIA.md`.
`settings.md`: incluídos `sudo dd`, `sudo mkfs`, `sudo shred` e `shred` nas sugestões de `deny`.
Rodar as suítes em `testes/` a cada mudança nos hooks.

## v1.5 — 2026-10-21
§8 Memória: índice `MEMORY.md` ≤4k caracteres, agrupado; históricas em `memory/arquivo/` + `LEIA.md`; conferir órfãs.

## v1.4 — 2026-10-21
Módulo `raycast` preenchido (antes só esqueleto): atalhos de estudo de pentest para Raycast (Windows)
e Ulauncher (Linux), com os mesmos comandos em `.ps1` e `.sh`.
`modulos/raycast/AULA.md`: aula que mapeia os atalhos que o usuário já tem (sub-rede, dispositivos,
ping, testar-porta, meus-ips, status-vpn) às fases de recon/enumeração, com boas práticas e aviso de
escopo. `modulos/raycast/scripts/`: `desec-abrir` (abre a academia), `desec-2fa` (TOTP lido do cofre
do sistema — SecretManagement/secret-tool —, mostra e copia; função TOTP pura no Windows), `desec-vpn`
(liga a VPN do lab, modo `wsl` padrão ou `kali` por SSH, flag de instalar; mostra o comando e confirma
antes do sudo), `desec-nota` (cria nota no Obsidian pelo modelo). `modulos/raycast/modelos/relatorio-pentest.md`:
template de relatório. Semente 2FA e `.ovpn` nunca entram no kit — ficam no cofre do sistema e em `~/desec/`.
Peso aproximado em tokens: repositório completo ~28.808 (115.234 caracteres ÷ 4).

## v1.3 — 2026-10-21
`bin/mapa.py`: comandos `frentes` (abertos agrupados por projeto), `marcar <ESTADO_X> <status>`
(troca o status no cabeçalho) e `abertura` (bloco curto de retomada, até 1.200 caracteres: prioridade 1
e urgência alta primeiro, depois os mais recentes); status novo `pausado`; `checar` avisa quando há
mais de 5 abertos.
`hooks/fiscal-economia.py`: na pasta genérica o início de sessão mostra só o bloco curto do
`mapa.py abertura`; alerta quando o modelo da sessão troca sem o usuário pedir (no `opusplan`, a troca
Opus↔Sonnet é normal e não alerta); o medidor mostra a família do modelo.
Peso aproximado em tokens: núcleo ~1.919; repositório completo ~22.843 (91.374 caracteres ÷ 4).

## v1.2 — 2026-10-21
`commands/kit-enviar.md`: passo 1 passa a cobrir a máquina sem clone local do kit — clona com
`gh repo clone <conta>/claude-kit` (conta inferida do endereço de onde o kit foi aplicado) antes do
`git pull`; a condição de parada do passo final deixa de ser "sem clone" e passa a ser "sem
`gh`/`git` configurado ou sem permissão de push".
Peso aproximado em tokens: núcleo sempre carregado (`nucleo/CLAUDE.md`) ~1.919 tokens
(7.676 caracteres ÷ 4); repositório completo ~21.627 tokens (86.508 caracteres ÷ 4).

## v1.1 — 2026-10-21
`LEIA-PRIMEIRO.md`: a IA não acrescenta nada à seção "Regras desta máquina" nem a cria quando não
existe; decisões da instalação ficam só no resumo final. (Teste real da T4: a IA registrava "bypass
não ligado" dentro da seção.)

## v1 — 2026-10-21
Primeira versão pública do kit: núcleo (`CLAUDE.md` genérico + preferências para claude.ai), skills
(brainstorm, debug, executar, engenharia-segura, pentest-professor), agentes (explorador,
implementador, mecanico), comandos (economia, kit-enviar), hooks opcionais em Python (aviso-risco,
fiscal-economia, titulo-conversa, comando-ditado) + `bin/mapa.py`, regras de mesclagem de
`settings.json` (`settings.md`), módulo `vps` (inativo até detecção/pedido) e esqueleto do módulo
`raycast` (a completar).
Peso aproximado em tokens: núcleo sempre carregado (`nucleo/CLAUDE.md`) ~1.919 tokens
(7.676 caracteres ÷ 4); repositório completo ~21.361 tokens (85.443 caracteres ÷ 4).
(Corrigido depois: a primeira medição dizia ~37.798 tokens porque contou arquivos fora do repositório.)
Pendência para a tarefa 2: hooks e `bin/mapa.py` ainda são só para Linux/macOS com Python 3 — a
conversão multiplataforma (Windows/`py`, sem shell fixo) é a próxima tarefa do plano.
