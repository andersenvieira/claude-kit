# settings.json: como o kit mexe nele

O `instalar.py` cuida disto sozinho. Este arquivo explica as regras para quem prefere conferir ou aplicar à mão.

1. Lê o `settings.json` atual. Não existe: cria um só com os hooks do kit. JSON inválido: para e não muda nada.
2. Só mexe em `hooks` e em `permissions.deny`, e só ACRESCENTA. `env`, `model`, `permissions.allow` e qualquer outra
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
   Hook de outra origem nunca é apagado.
4. O comando gravado chama o Python direto, com caminho absoluto resolvido na instalação, sem shell Unix:
   - Linux: `'/usr/bin/python3' -X utf8 '/home/<usuario>/.claude/hooks/<nome>.py'`
   - Windows: `"C:/Python312/python.exe" -X utf8 "C:/Users/<usuario>/.claude/hooks/<nome>.py"`
   As aspas entram SEMPRE (simples no Linux, duplas no Windows), mesmo sem espaço no caminho.
5. Tabela de hooks (evento, ferramenta, script, limite em segundos):
   - UserPromptSubmit: comando-ditado, projeto-citado, aviso_contexto, freio-pausa (5)
   - PreToolUse `Bash|PowerShell`: aviso-risco (5)
   - PreToolUse `Bash`: guarda-fluxo, guarda-producao (5)
   - PreToolUse `Edit|Write|MultiEdit`: guarda-docs (5)
   - PreToolUse `Edit|Write|MultiEdit|NotebookEdit`: guarda-producao (5)
   - Stop: situacao-em-dia, estado_em_dia (10)
   - SessionStart `compact|clear`: reinjetar_estado (5)
   - SessionStart `startup`: kit_versao_aviso (5)
6. `permissions.defaultMode: bypassPermissions` nunca é ligado pelo instalador. Só com ok explícito do dono, e com
   o `aviso-risco` instalado.
7. O `guarda-docs` pede o ok do dono para qualquer edição, pelo agente, do `settings.json`, do `settings.local.json`
   e dos hooks instalados em `~/.claude/hooks/` (são as proteções do kit). O instalador escreve por fora, com backup.
8. Limites do `aviso-risco` (é um filtro por texto, feito para errar para o lado de pedir ok):
   - Comando com mais de 16 KB (16384 caracteres) não é analisado: o hook nega com "comando grande demais" e pede para
     dividir em partes menores ou pedir ok ao dono. A decisão fica no log `~/.claude/state/aviso-risco-bloqueios.log`.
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
9. Nunca escreva segredo neste arquivo nem em exemplo dele.
