# claude-kit

Kit de método de trabalho para o Claude Code: um `CLAUDE.md` enxuto, agentes, skills, hooks de segurança e um
instalador que simula antes de mexer e desfaz com um comando. Genérico e público: nada de máquina, pessoa ou
cliente específico. O que é de cada máquina nasce nela (`/kit-perfil`) e nunca volta para este repositório.

Versão em teste: branch `v4` (veja `VERSAO`). Estável: branch `main`.

## Instalar

Linux:
```
git clone -b v4 https://github.com/andersenvieira/claude-kit ~/claude-kit && python3 ~/claude-kit/instalar.py
```
Windows (PowerShell):
```
git clone -b v4 https://github.com/andersenvieira/claude-kit $HOME\claude-kit; py $HOME\claude-kit\instalar.py
```
Sem `--aplicar` o instalador só mostra o que faria (nada muda). Para instalar de verdade, repita o comando com
`--aplicar` no fim. Para desfazer: `--voltar` mostra o que seria desfeito (nada muda) e `--voltar --aplicar` desfaz.
Depois, abra uma sessão nova e rode `/kit-perfil`.

## O que o instalador garante
- Só copia o que está no `MANIFESTO.txt`. Nunca toca `rules/`, `local/`, `memory/`, `projects/` nem credenciais.
- Backup em `~/.claude/backups/kit-AAAAMMDD-HHMMSS/` antes de qualquer troca; `--voltar --aplicar` devolve tudo
  (com o mesmo modo de arquivo de antes) e move o que foi criado para `novos/` (nada é apagado). O `manifesto.json`
  do backup é conferido antes: caminho fora da lista permitida ou dentro de pasta que seja link, e ele recusa.
- No `settings.json` só acrescenta: os hooks do kit que faltam (sem duplicar, sem apagar hook de outra origem) e
  as negações de leitura de `.env` e `~/.ssh` em `permissions.deny` (veja `settings.md`).
- Não substitui um `CLAUDE.md` que não seja o do kit (sem a marca `<!-- claude-kit` na primeira linha): avisa e
  segue com o resto. Não escreve através de link simbólico (no arquivo ou nas pastas dentro do destino).
- Duas execuções com `--aplicar` ao mesmo tempo: a segunda para (arquivo `.kit-instalando.lock`; esquecido após 10 min).
- Testa cada hook (entrada vazia, saída 0 em até 2 s) antes de aplicar; se algum falhar, não muda nada.
- Confere que `rules/`, `local/` e `memory/` ficaram iguais; se mudaram, desfaz.
- Rodar de novo com tudo em dia não muda nada.

## Atualizar
Dentro do Claude Code: `/kit-atualizar`. Ao abrir uma sessão, o kit avisa em 1 linha quando há versão nova
(lê só um arquivo de cache; a busca roda em segundo plano e falha calada).

## Linux × Windows
| Item | Linux | Windows |
|---|---|---|
| Comando do instalador | `python3 instalar.py` | `py instalar.py` |
| Comando dos hooks no `settings.json` | `<python> -X utf8 <caminho absoluto>` | igual, com barras normais (`C:/Users/...`) |
| Shell nos hooks | nenhum (o Python é chamado direto) | nenhum |
| Perfil: serviços | `systemctl` (sem systemd: "não coletado") | PowerShell `Get-Service`, ou `sc query` |
| Perfil: portas | `ss -ltn` (só número e "local/rede") | `netstat -ano -p TCP` (sem endereço e sem PID) |
| Perfil: agendamentos | `crontab -l` (só a contagem) | `schtasks /query` (só a contagem) |
| Perfil: containers | `docker ps` (se houver) | `docker ps` (se houver) |
| Busca de versão em segundo plano | processo separado (`start_new_session`) | processo separado (`DETACHED_PROCESS`) |
| Permissão dos arquivos de perfil | modo 600/700 | o modo vale pouco; vale a permissão da pasta do usuário |
| `aviso-risco` (avisa e bloqueia) | ferramenta `Bash` | `Bash` e `PowerShell` (CMD e PowerShell cobertos) |
| `guarda-producao`, `guarda-fluxo` | ferramenta `Bash` | só `Bash` (PowerShell não coberto) |
| Testado | sim | **não testado em Windows real** (lógica testada por simulação) |

## Segurança e privacidade
O `perfil.py` só lê, mostra tudo e só grava depois do ok. Nunca coleta `.env`, chaves, `~/.ssh`, credenciais,
histórico, variáveis de ambiente, linha de comando de processo, conteúdo do crontab, IP, MAC nem arquivos do Zabbix;
linha com senha, token, chave ou IP vira `[omitido]`.

## Testes
`python3 -m unittest discover -s testes -t .` (só biblioteca padrão; usa um HOME falso, nunca o seu `~/.claude`).
