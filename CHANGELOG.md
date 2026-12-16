# CHANGELOG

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
