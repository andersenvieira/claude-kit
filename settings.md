# settings.json — regras de mesclagem (v3)

Não é um `settings.json` pronto. É como misturar o kit no `~/.claude/settings.json` que já existe
(ou criar um novo), sem apagar nada e sem segredo no arquivo.

1. **Ler o atual primeiro.** Se não existir, criar um só com o que o kit precisa.
2. **`permissions.deny`**: unir listas, sem remover nem duplicar. O kit acrescenta:
   `Bash(sudo rm:*)`, `Bash(sudo dd:*)`, `Bash(sudo mkfs:*)`, `Bash(sudo shred:*)`, `Bash(mkfs:*)`,
   `Bash(dd:*)`, `Bash(shred:*)`, `Bash(*migrate:fresh*)`, `Bash(*migrate:refresh*)`, `Bash(*db:wipe*)`
   e o bloqueio de leitura de chave SSH (`Read(~/.ssh/id_*)`).
3. **`permissions.defaultMode`**: `bypassPermissions` só com ok explícito do dono. Sem ok, fica o padrão.
4. **`hooks`** (o kit v3 tem cinco; só o `projeto-citado` põe texto no contexto, e só uma linha quando o pedido cita um projeto):
   - `aviso-risco` em `PreToolUse`, matcher `Bash`: bloqueia o catastrófico, avisa o arriscado.
   - `comando-ditado` em `UserPromptSubmit`: barra "/clear." ditado com pontuação.
   - `guarda-fluxo` em `PreToolUse`, matcher `Bash`: barra commit e push direto no main/master.
   - `projeto-citado` em `UserPromptSubmit`: pedido cita um projeto, acrescenta uma linha com pastas e situação.
   - `situacao-em-dia` em `Stop`: código mudou e a situação do projeto não, pede para atualizar (uma vez por resposta).
   Os dois últimos precisam da pasta `~/.claude/kit/`.
   Para cada um: se não existe, mostre o nome e o que faz, espere o ok e acrescente à lista do evento
   (sem substituir hooks que já estavam lá). Se existe com outro conteúdo, mostre a diferença e pergunte.
   Nunca apague hook que não é do kit.
   Comando: Linux/macOS `python3 ~/.claude/hooks/<nome>.py`; Windows `py "%USERPROFILE%\.claude\hooks\<nome>.py"`.
5. **Hooks da v2.3 que saíram** (`fiscal-economia`, `titulo-conversa`): se estiverem no `settings.json`,
   mostre ao dono e remova só com ok (guarde o bloco antigo no backup).
6. **Outras chaves** (`env`, `model`...): preservar; só acrescentar se o dono pedir.
7. **Nunca escrever segredo** (token, senha, chave, IP real) aqui nem em exemplo.
8. Mostre o diff final ao dono antes de salvar.
