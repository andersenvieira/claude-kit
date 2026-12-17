# Comandos do kit

Você não precisa digitar nada: fale do projeto pelo nome ("como está o meuprojeto?") e o Claude usa isto sozinho.
A tabela serve para conferir o que ele está fazendo, ou para rodar na mão se quiser.

Como rodar: `python3 ~/.claude/kit/kit.py <comando>`. Atalho opcional no terminal:
`alias kit='python3 ~/.claude/kit/kit.py'` (no `~/.bashrc`), e aí basta `kit <comando>`.

| Comando | Para que serve | Exemplo |
|---|---|---|
| `kit onde <nome>` | Onde fica o projeto (dev, produção, site), situação e onde está o que falta | `kit onde meuprojeto` |
| `kit projetos` | Mapa de todos os projetos desta máquina; avisa apelido repetido | `kit projetos` |
| `kit pendencias` | O que falta em cada frente em andamento, uma linha por frente. Se houver frente em andamento fora dos projetos mapeados (só confere `~/docs` e a pasta atual), avisa em 1 linha: "há frentes fora de ~/dev: <caminho>" | `kit pendencias` |
| `kit conferir` | Confere os arquivos de situação: campos, tamanho, frente renomeada, documento novo sem registro. No índice, aceita `: ` ou ` — ` (travessão) depois de `- nome (status)` e de `- caminho.md`; linha fora disso aparece com o formato esperado | `kit conferir` |
| `kit iniciar` | Cria `docs/situacao.md` no projeto da pasta atual (não sobrescreve) | `kit iniciar` |
| `kit frente <nome>` | Cria `docs/frentes/<nome>.md` e põe no índice | `kit frente login "refazer a tela de login"` |
| `kit concluir <nome>` | Frente terminada: arquiva e grava uma linha em `docs/historico.md` | `kit concluir login` |
| `kit migrar` | Mostra como os `ESTADO_*.md` antigos virariam frentes; com `--aplicar`, cria (não apaga nada) | `kit migrar --aplicar` |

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
Apelidos (`apelidos:` no cabeçalho) são outros jeitos de chamar: "fila card", "cartões da fila".

## Configuração (uma vez por máquina)
`~/.config/kit/config.json`, criado na instalação com as suas respostas:
```json
{"dev": "~/dev", "prod": "/var/www", "extras": []}
```
`dev`: pasta com um projeto por subpasta. `prod`: pasta-mãe dos sites em produção (`""` se não houver).
`extras`: outras pastas de projeto. O site (domínio) é lido do nginx sozinho.

## Automático (hooks)
- `guarda-producao`: comando ou edição que grava na pasta de produção pergunta ao dono antes. Ler e
  publicar pelo `deploy.sh` passam. O kit também não grava `docs/` na produção (`migrar`, `iniciar`, `frente`).
- `projeto-citado`: você citou um projeto, ele acrescenta uma linha com pastas, situação e onde está o Falta.
- `situacao-em-dia`: no fim da resposta, se o código mudou e a frente não, ou se um documento mudou de nome
  ou apareceu sem registro, pede ao Claude para acertar antes de encerrar. Só cobra os arquivos de situação
  mexidos agora; pendência antiga aparece no `kit conferir`.
