# claude-kit

Kit de método de trabalho para o Claude Code: um `CLAUDE.md` enxuto, agentes, skills, hooks de segurança e um
instalador que simula antes de mexer e desfaz com um comando. Genérico e público: nada de máquina, pessoa ou
cliente específico. O que é de cada máquina nasce nela (`/kit-perfil`) e nunca volta para este repositório.

Versão estável: branch `main` (veja `VERSAO`). O que ainda está em teste sai antes no branch `v4`.

## Instalar

Linux:
```
git clone -b main https://github.com/andersenvieira/claude-kit ~/claude-kit && python3 ~/claude-kit/instalar.py
```
Windows (PowerShell):
```
git clone -b main https://github.com/andersenvieira/claude-kit $HOME\claude-kit; py $HOME\claude-kit\instalar.py
```
Sem `--aplicar` o instalador só mostra o que faria (nada muda). Para instalar de verdade, repita o comando com
`--aplicar` no fim. Para desfazer: `--voltar` mostra o que seria desfeito (nada muda) e `--voltar --aplicar` desfaz. A simulação mostra o diff do `settings.json` e dos hooks e imprime o comando com a pasta exata; `--voltar` só aceita pasta `backups/kit-AAAAMMDD-HHMMSS` dentro de `~/.claude`.
Depois, abra uma sessão nova e rode `/kit-perfil`.

### Passo manual: compactar depois de pausa longa
O kit não tem mais hook que barra ou avisa sobre contexto: isso é do próprio Claude Code. No `settings.json`, dentro
de `env`, ponha `"CLAUDE_CODE_IDLE_COMPACT_MIN_TOKENS": "100000"` (Claude Code 2.1.290 ou mais novo). Detalhes e
limites no `settings.md`.

### Preparar máquina limpa (guiado)
Para configurar uma máquina nova passo a passo (pré-requisitos, Claude Code, `agy`, Kit v4 via `instalar.py`, espelho em `~/.gemini/config/rules/`, acesso remoto sem `root`, Tailscale, backup e assistente de logins SSH), cada alteração exige `ok` explícito. No terminal interativo (SSH), abre o menu estilo `massgrave.dev` (setas ↑/↓ e teclas numéricas) com status ao vivo, detecção/reinstalação de falhas, ajuste opcional de `PATH` + atalho `kit-preparar` e passo a passo de logins (`--simular` e `--nao-interativo` rodam em simulação pura):

Linux (máquina limpa sem `git`/`curl`/`python3` já garante os pré-requisitos antes do clone):
```
sudo apt update && sudo apt install -y git python3 curl && git clone -b main https://github.com/andersenvieira/claude-kit ~/claude-kit && bash ~/claude-kit/preparar.sh
```
Se `git`, `python3` e `curl` já existirem, rode direto `bash ~/claude-kit/preparar.sh` (ou `kit-preparar` após criar o atalho).

Windows (PowerShell):
```
git clone -b main https://github.com/andersenvieira/claude-kit $HOME\claude-kit; & "$HOME\claude-kit\preparar.ps1"
```
Em automações sem perguntas (`--nao-interativo`) ou simulação direta (`--simular`), nada muda sem `--aplicar`; instaladores externos e `sudo` ficam bloqueados salvo uso explícito de `--aceitar-externos` / `--aceitar-sudo`. Atalhos diretos úteis: `--menu`, `--logins` e `--reinstalar <modulo>`.

## Como o time trabalha (5.0)
- **Modos**, ligados por uma frase do dono: "modo reunião" (só opina, nada muda), "modo novo" (funcionalidade nova, com plano),
  "modo dev" (execução) e "modo debug" (causa antes da correção). Sai com "sair do modo". Conversa que começa sem destino
  recebe um menu por botão (desenvolvimento novo, correção, suporte ou infraestrutura, ideia ou estudo). Detalhe na skill `modos`.
- **Caixa de ideias** com análise sob demanda (skill `caixa-de-ideias`) e **agente novo por entrevista** (skill `novo-agente`).
- **Manual da máquina**: antes de propor software para o servidor, o time lê `~/docs/maquina/`, se existir.
- **Agentes**: `analista`, `arquiteto`, `dev`, `qa`, `revisor-seg`, `devops`, `investigador` e `fiscal` (confere, só lendo, que nenhum
  agente tocou produção ou banco real). Modelo e esforço de cada um: `kit/MODELOS.md`.
- **Identidade visual única**: a skill `frontend` manda ler `skills/frontend/guia-design.md` (botão, menu e tokens).
- **Resposta curta**: a primeira linha é o resultado; depois, só o que pede decisão; o detalhe vai para um arquivo.

## O que o instalador garante
- Só copia o que está no `MANIFESTO.txt`. Nunca toca `rules/`, `local/`, `memory/`, `projects/` nem credenciais.
- Backup em `~/.claude/backups/kit-AAAAMMDD-HHMMSS/` antes de qualquer troca; `--voltar --aplicar` devolve tudo
  (com o mesmo modo de arquivo de antes) e move o que foi criado para `novos/` (nada é apagado). O `manifesto.json`
  do backup é conferido antes: caminho fora da lista permitida ou dentro de pasta que seja link, e ele recusa.
- No `settings.json` só acrescenta: os hooks do kit que faltam (sem duplicar, sem apagar hook de outra origem) e
  as negações de leitura de `.env` e `~/.ssh` em `permissions.deny` (veja `settings.md`). A única retirada é a das
  peças que o próprio kit aposentou: o arquivo vai para o backup, o registro dele sai do `settings.json`, e
  `--voltar --aplicar` devolve os dois.
- Não substitui um `CLAUDE.md` que não seja o do kit (sem a marca `<!-- claude-kit` na primeira linha): avisa e
  segue com o resto. Não escreve através de link simbólico (no arquivo ou nas pastas dentro do destino).
- Duas execuções com `--aplicar` ao mesmo tempo: a segunda para (arquivo `.kit-instalando.lock`; esquecido após 10 min).
- Testa cada hook (entrada vazia, saída 0 em até 2 s) antes de aplicar; se algum falhar, não muda nada.
- Confere que `rules/`, `local/` e `memory/` ficaram iguais; se mudaram, desfaz.
- Rodar de novo com tudo em dia não muda nada.

## Atualizar
Dentro do Claude Code: `/kit-atualizar`. Ao abrir uma sessão, o kit avisa em 1 linha quando há versão nova
(lê só um arquivo de cache; a busca roda em segundo plano e falha calada).

**Consulta à internet:** a cada 12 horas (no máximo), o kit pergunta ao GitHub (`raw.githubusercontent.com`, e `gh` se
existir) qual é a versão do canal que você instalou. Vai só o endereço do repositório, sem dado seu. Para desligar
(sem aviso e sem consulta): defina `KIT_AVISO_VERSAO=0` no ambiente ou crie o arquivo vazio `~/.claude/local/sem-aviso`
(`%USERPROFILE%\.claude\local\sem-aviso` no Windows). `/kit-atualizar` continua funcionando quando você pedir.

## Linux × Windows
| Item | Linux | Windows |
|---|---|---|
| Comando do instalador | `python3 instalar.py` | `py instalar.py` |
| Comando dos hooks no `settings.json` | `<python> -X utf8 <caminho absoluto>` | igual, com barras normais (`C:/Users/...`) |
| Shell nos hooks | nenhum (o Python é chamado direto) | nenhum |
| Perfil: serviços | `systemctl` (sem systemd: "não coletado") | PowerShell `Get-Service`, ou `sc query` |
| Perfil: portas | `ss -ltn` (só número e "local/rede") | `netstat -ano -p TCP` (sem endereço e sem PID) |
| Perfil: agendamentos | `crontab -l` (só a contagem) | `schtasks /query` (só a contagem) |
| Estado da máquina (`coletar.py`) | systemctl, ss, `crontab -l`, `df -P -l` | PowerShell (.NET, sem CIM/WMI), `netstat` (cp850), `schtasks` |
| Perfil: containers | `docker ps` (se houver) | `docker ps` (se houver) |
| Busca de versão em segundo plano | processo separado (`start_new_session`) | processo separado (`DETACHED_PROCESS`) |
| Permissão dos arquivos de perfil | modo 600/700 | o modo vale pouco; vale a permissão da pasta do usuário |
| `aviso-risco` (avisa, pergunta ou nega) | ferramenta `Bash` | `Bash` e `PowerShell` (CMD e PowerShell cobertos) |
| `guarda-producao`, `guarda-fluxo` | ferramenta `Bash` | só `Bash` (PowerShell não coberto) |
| `guarda-sistema` (sudo, pasta do sistema, banco, pasta do Claude, agente só leitura) | `Bash`, `Edit`, `Write` | `Bash`, `Edit`, `Write` (PowerShell não coberto) |
| Testado | sim | **não testado em Windows real** (lógica testada por simulação) |

## Segurança e privacidade
O hook `guarda-sistema` é um filtro do texto do comando, não um isolamento (o que ele não cobre está no CHANGELOG). Ele pergunta ao dono antes do que mexe na máquina: `sudo` e comando sobre pasta do sistema fora da
lista de leitura, serviço, agendamento, instalação global, SQL que grava fora de banco de teste, `artisan migrate` em banco
real e gravação na pasta do Claude ou no config do kit. Agente só leitura (qa, revisor-seg, investigador, fiscal) que tenta
gravar fora da pasta temporária, de `~/testes` (área de teste do `kit area`; não vale se for atalho) e de `~/docs` é negado. Gravar em `docs/aprovacoes.md` pelo shell é negado. Ele segue variável, link, `$(...)` e `xargs`
do próprio comando, mas não vê o que só existe na hora de rodar (script por arquivo, variável do ambiente).

O `perfil.py` só lê, mostra tudo e só grava depois do ok. Nunca coleta `.env`, chaves, `~/.ssh`, credenciais,
histórico, variáveis de ambiente, linha de comando de processo, conteúdo do crontab, IP, MAC nem arquivos do Zabbix;
linha com senha, token, chave, credencial, e-mail, telefone, CPF ou IP vira `[omitido]`. Também não grava nome de
usuário nem de domínio: do nome da máquina fica só o primeiro pedaço, e o domínio do Windows vira só "sim" ou "não".

**Nome da máquina nas sessões remotas.** O perfil guarda o apelido e mostra o comando
`claude remote-control --name "<apelido>"` (o mesmo no Windows e no Linux). Quem roda é o dono, no terminal dele: o kit
não renomeia nada sozinho e não tem hook de título.

## Estado da máquina (`coletar.py`, sem IA)
`python3 ~/.claude/kit/coletar.py` (no Windows, `py`) só lê e mostra o resumo na tela. Com `--atualizar` grava, em
`~/.claude/local/estado-maquina.md` (até 40 linhas, modo 600): sistema e versões de python, git e claude, disco, tarefas
agendadas (só a contagem), portas em escuta (sem endereço), serviços em execução e **o que mudou desde a coleta anterior**.
O Claude lê esse arquivo antes de explorar a máquina (linha em `rules/maquina.md`, criada por `/kit-perfil`; máquina que já
tem esse arquivo recebe a linha com `/kit-perfil` pedindo `--substituir`, que guarda cópia), em vez de rodar tudo de novo.
Fonte que falha fica "não coletado" sem derrubar as outras. **O kit não instala agendamento.** Para
rodar sozinho, quem decide e cria é o dono da máquina (agendar exige o ok dele). Exemplos (o caminho já usa `$HOME` / `%USERPROFILE%`):
```
# Linux (crontab -e): todo dia às 06:07
7 6 * * * python3 "$HOME/.claude/kit/coletar.py" --atualizar >/dev/null 2>&1
# Windows, no Prompt de Comando (cmd, não PowerShell): todo dia às 06:07
schtasks /create /tn "kit-coletar" /sc daily /st 06:07 /tr "py \"%USERPROFILE%\.claude\kit\coletar.py\" --atualizar"
```
Para desfazer: `crontab -e` e apagar a linha, ou `schtasks /delete /tn "kit-coletar"`.
Agendado, o `claude` costuma ficar fora do PATH e a versão dele some do resumo (some só ela). O exemplo do `schtasks` não foi testado em Windows real.

## Testes
`python3 -m unittest discover -s testes -t .` (só biblioteca padrão; usa um HOME falso, nunca o seu `~/.claude`).
