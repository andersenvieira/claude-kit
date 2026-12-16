---
name: kit-coletar
description: Atualiza o resumo do estado desta máquina (serviços, portas, disco, tarefas, versões) sem usar IA; só leitura.
disable-model-invocation: true
---
O resumo fica em `~/.claude/local/estado-maquina.md` (até 40 linhas). Quem escreve nele é o `coletar.py`, não eu.
1. Rode `python3 ~/.claude/kit/coletar.py` (no Windows, `py`), sem `--atualizar`: só mostra, não grava.
2. Mostre ao dono, em português simples, o que veio e o que mudou desde a coleta anterior. `[omitido]` é segredo ou endereço escondido pelo filtro.
3. Com ok, rode com `--atualizar` e diga onde gravou.
4. Agendar a coleta (cron ou Tarefa Agendada) é decisão do dono: não crie agendamento. O README mostra o comando.
Termine com a próxima ação recomendada.
