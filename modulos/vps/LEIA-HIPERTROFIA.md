# `hipertrofia.py` — saúde semanal da máquina (módulo vps)

Semáforo de 30 linhas no máximo: disco (com previsão de quando enche), backup e eventos dos últimos 7 dias.
Só leitura; não envia nada para fora da máquina.

## Instalar (só com o pedido do usuário)
1. Copiar `hipertrofia.py` para `~/.claude/bin/` (precisa de `cerebro_config.py` na mesma pasta ou em `bin/` do kit).
2. Em `~/.config/cerebro/config.json`, opcional (sem a chave a linha sai "Não verificado"):
   `"painel_db"`: sqlite com `serie(m, ts, v)` (`m='disco'`, v em %) e `eventos(ts, tipo, gravidade)`;
   `"hipertrofia": {"backup_dir": "/pasta/dos/backups"}` com uma subpasta `AAAA-MM-DD` por backup.
3. Teste: `python3 ~/.claude/bin/hipertrofia.py --seco` (não grava) e `--simula-cheio` (força o vermelho).
4. Agendar (crontab/timer) só com o ok do dono da máquina e backup do crontab antes. O código de saída é 2
   quando há vermelho: o agendador decide como avisar. Relatório em `<docs_dir>/saude/saude-AAAA-MM-DD.md`.

## Lições de uso
- Limiar de alerta de silêncio/ruído não se chuta: calibre refazendo o passado (`--data AAAA-MM-DD`) e
  contando quantos alertas teria dado por mês antes de ligar qualquer aviso.
- Fonte sem leitura (pasta root-only, banco ausente) vira "Não verificado" + o comando que confere, nunca verde.
