# LEIA-PRIMEIRO — manual para a IA aplicar este kit

Você (a IA) está lendo este arquivo porque alguém disse algo como "aplique o kit de <link deste
repositório>". Este arquivo é o manual completo: siga-o na ordem, sem pular etapas, e sem inventar
método diferente do que está escrito aqui.

**De onde vêm os arquivos**: todo caminho citado aqui (ex.: `nucleo/CLAUDE.md`) se lê em
`https://raw.githubusercontent.com/andersenvieira/claude-kit/main/<caminho>`. Repositório:
`https://github.com/andersenvieira/claude-kit` (atalho: `undersec.com.br/kit`). Versão antiga:
troque `main` pela tag (`v1`, `v2`…).

## 1. Descubra onde você está rodando

- **Claude Code em Linux/macOS**: pasta de configuração é `~/.claude`.
- **Claude Code em Windows**: pasta de configuração é `%USERPROFILE%\.claude`.
- **Claude Code web**: mesma pasta `~/.claude` do ambiente onde a sessão web roda; se o ambiente for
  efêmero, isso também vale ser dito ao usuário (o kit não "fica" depois que o ambiente morre, a
  menos que haja algum volume persistente).
- **Chat do claude.ai (sem Claude Code)**: não há pasta de arquivo nem hooks. Aplicar só o conteúdo
  de `nucleo/preferencias-claude-ai.md`, colado nas Preferências do app/chat. Não tentar criar
  arquivo nenhum.
- **Android (app claude.ai)**: trate como controle remoto de outra sessão — nada a instalar aqui.

Se não tiver certeza de qual ambiente é, pergunte antes de criar qualquer arquivo.

## 2. Regras gerais antes de escrever qualquer coisa

- **Crie cada arquivo com as suas próprias ferramentas de edição (Write/Edit), nunca com um script
  de instalação.** Este kit não tem `.sh`/`.tar.gz` de instalação — é você, a IA, que lê este manual
  e recria os arquivos um a um.
- **Backup do que já existe**: antes de sobrescrever qualquer arquivo que já exista na pasta
  `~/.claude` (ou equivalente), copie o original para `<arquivo>.bak-AAAAMMDD` (data de hoje).
  Nunca sobrescreva sem backup.
- **Nunca toque na seção "Regras desta máquina"** (ou equivalente) que já exista no `CLAUDE.md` do
  usuário. Essa seção é local, não vem deste kit. Se o `CLAUDE.md` atual tiver essa seção, preserve-a
  integralmente ao mesclar o conteúdo de `nucleo/CLAUDE.md`. Isso inclui **não acrescentar** nada
  nela, nem criar essa seção se ela não existir. **Única exceção: a entrevista da seção 3a**, que cria
  a seção quando ela falta, ou mostra o acréscimo e só grava com ok quando ela já existe. Decisões da instalação (ex.: bypass recusado,
  módulo não instalado) vão só no resumo final para o usuário, nunca no `CLAUDE.md`.
- **Bypass de permissão só com ok explícito do usuário.** Ver `settings.md` para as regras de
  mesclagem do `settings.json`.
- **Hook novo ou hook que mudaria de conteúdo: só com ok do usuário, mostrando o nome do hook antes
  de aplicar.** Não instale hook silenciosamente.
- **Regra dos módulos** (`modulos/<nome>/`): se o que o módulo precisa **já existe** na máquina
  (hook, script, configuração), use o que já está lá — não reinstale por cima. Se **não existe**,
  só instale esse módulo quando o usuário pedir explicitamente (ex.: "aplique o kit com vps").
  Nunca instale um módulo "de brinde" junto do núcleo.
- **`aplique a versão vN`**: se o usuário pedir uma versão específica, leia o conteúdo dessa versão
  pela tag/release correspondente no repositório (não a mais nova), e aplique a partir dali.

## 3. Ordem de aplicação

1. Leia `VERSAO` neste repositório — guarde o número. Depois faça a **entrevista da seção 3a**, se
   couber (antes de escrever qualquer arquivo: as respostas mudam o que você grava).
2. Leia `nucleo/CLAUDE.md` e mescle no `~/.claude/CLAUDE.md` do usuário, preservando a seção
   "Regras desta máquina" existente (regra acima). Se não existir `CLAUDE.md`, crie com o conteúdo
   de `nucleo/CLAUDE.md`.
3. Copie `skills/*` para `~/.claude/skills/` (um subdiretório por skill, mantendo o `SKILL.md` e
   arquivos auxiliares).
4. Copie `agents/*.md` para `~/.claude/agents/`.
5. Copie `commands/*.md` para `~/.claude/commands/`.
6. Se o ambiente tem Python 3.7+ disponível (`python3 --version`, `py --version` ou `python --version`
   funciona e mostra 3.7 ou mais): copie
   `hooks/*.py` para `~/.claude/hooks/` e `bin/mapa.py` + `bin/cerebro*.py` para `~/.claude/bin/`, e siga
   `settings.md` para ligar os hooks no `settings.json` (só com ok, mostrando o nome de cada hook). Se não há
   Python, pule os hooks e avise o usuário que essa parte do kit foi pulada por falta de Python.
   **Criar o seu cérebro** (mapa da máquina que as skills consultam com `cerebro.py busca`): rode
   `python3 ~/.claude/bin/cerebro.py iniciar`. Ele lê o nginx (conf.d e sites-enabled) e `~/dev`, mostra a
   proposta de `~/.config/cerebro/config.json` (pasta dos sites, portas de proxy, fuso, aprovador) e só grava
   com ok; depois monta o grafo. Mostre a proposta ao usuário antes de confirmar (sem terminal: `--sim` depois
   do ok dele). Passe o que a entrevista respondeu: `--fuso <fuso> --aprovador <nome>`. Depois: `cerebro.py busca <termo>`;
   `cerebro.py inventario` refaz o grafo. Sem Python, as skills usam `mapa.py busca` no lugar.
7. Para cada pasta em `modulos/`: leia o `LEIA.md` dela e decida, pela regra do passo 2, se instala
   agora ou só documenta que existe e fica à espera do pedido do usuário.
8. No fim, **liste para o usuário** o que foi feito: arquivos criados, arquivos com backup, módulos
   aplicados ou pulados, hooks pendentes de ok, e se a entrevista foi feita ou pulada (pulada → valem
   os padrões; ele pode dizer "refaça a entrevista" quando quiser).
9. **Grave a versão aplicada** em `~/.claude/kit-versao` (um arquivo com só o número da versão).

## 3a. Entrevista do 1º uso

**Quando:** não existe `~/.claude/kit-versao`, ou o `~/.claude/CLAUDE.md` não tem a seção
"Regras desta máquina", ou o usuário disse "refaça a entrevista". Em reaplicação normal, pule e só
lembre no resumo final que a frase "refaça a entrevista" existe. O usuário pode pular a qualquer
momento: aí valem os padrões do kit.

**Como:** pergunte com a ferramenta de perguntas de múltipla escolha (AskUserQuestion), com a opção
proposta primeiro e "Outro" para texto livre. Sem essa ferramenta (chat do claude.ai, terminal sem
ela): lista numerada em texto, uma rodada por mensagem. Proponha sempre, nunca pergunte em branco.
O idioma não vira pergunta: vale o da conversa, e você diz isso.

**Rodada 1 — genérica (toda máquina):**
1. **Nome:** proposto a partir de `git config user.name` (ou do usuário do sistema). Para a IA saber
   com quem fala.
2. **Fuso:** proposto a partir de `timedatectl` / `TZ` / relógio do sistema, com 2 alternativas.
3. **Aprovador:** quem dá o ok no que é arriscado (produção, apagar, dinheiro, senha) — "só você"
   ou "você e outra pessoa (diga quem)".
4. **Estilo:** "direto e curto (padrão do kit)" ou "mais explicado".

**Rodada 2 — conforme o uso:**
5. **Uso da máquina:** só programar · servidor com sites (VPS/nginx) · escritório/pessoal.
6. **Pasta do dev:** proposta `~/dev` ou a pasta onde achar projetos com `.git`.
7. **Produção:** "não há aqui" ou a pasta detectada pelo `root` do nginx.
8. **Módulos e skills extras** (várias escolhas): cada pasta de `modulos/` (vps, raycast) e a skill
   `pentest-professor`. Só instale o que for marcado (regra dos módulos).

**Onde gravar** (nunca no repositório do kit — é público):
- No `~/.claude/CLAUDE.md`, seção `## Regras desta máquina` (criar no fim, se faltar), uma linha por
  resposta: usuário (chamar pelo nome), fuso, idioma, aprovador e o que exige ok dele, dev em `<pasta>`,
  produção em `<pasta>` ("produção não se edita: trabalho no dev e publico só a pedido"). Estilo
  "mais explicado" → linha "explicar o porquê em 1–2 frases; o resto do estilo continua".
- Uso VPS: `cerebro.py iniciar --fuso <fuso> --aprovador <nome>` no passo 6.
- Chat do claude.ai: preencha o bloco "Sobre mim" no fim de `nucleo/preferencias-claude-ai.md`
  antes de entregar o texto para colar.

## 4. Lista exata de arquivos que este kit cria (núcleo, sem módulos)

Ao aplicar o núcleo completo numa máquina nova, os arquivos de destino são:

```
~/.claude/CLAUDE.md                     (com "Regras desta máquina" vinda da entrevista)
~/.claude/kit-versao
~/.claude/skills/brainstorm/SKILL.md
~/.claude/skills/debug/SKILL.md
~/.claude/skills/engenharia-segura/SKILL.md
~/.claude/skills/executar/SKILL.md
~/.claude/skills/pentest-professor/SKILL.md
~/.claude/skills/pentest-professor/camadas-e-metodologia.md
~/.claude/skills/pentest-professor/laboratorio.md
~/.claude/skills/pentest-professor/relatorio.md
~/.claude/agents/explorador.md
~/.claude/agents/implementador.md
~/.claude/agents/mecanico.md
~/.claude/commands/economia.md
~/.claude/commands/kit-enviar.md
~/.claude/hooks/aviso-risco.py          (se houver Python)
~/.claude/hooks/fiscal-economia.py      (se houver Python)
~/.claude/hooks/titulo-conversa.py      (se houver Python)
~/.claude/hooks/comando-ditado.py       (se houver Python)
~/.claude/bin/mapa.py                   (se houver Python)
~/.claude/bin/cerebro.py, cerebro_config.py, cerebro_custo.py, cerebro_grafo.py,
  cerebro_kanban.py, cerebro_iniciar.py  (se houver Python)
~/.config/cerebro/config.json           (criado por `cerebro.py iniciar`, com ok)
~/docs/cerebro/grafo.json, kanban.json  (gerados pelo cérebro; cópia em ~/.local/share/cerebro/)
```

No chat puro do claude.ai (sem Claude Code), nenhum desses arquivos é criado — só o texto de
`nucleo/preferencias-claude-ai.md` colado nas Preferências.

Módulo `vps` (só quando detectado ou pedido), arquivos adicionais:
```
~/.claude/hooks/sentinela-vps.py
~/.claude/hooks/ai-heartbeat.sh
~/.claude/bin/sessoes.py
```
E a regra do módulo (texto, não arquivo): regras "desta máquina" generalizadas entram na seção já
existente do `CLAUDE.md` local, sem sobrescrever o que já havia.

Módulo `raycast` (só quando detectado ou pedido): nenhum arquivo é criado automaticamente — é
esqueleto a completar; ver `modulos/raycast/LEIA.md`.

## 5. Este arquivo serve de teste

A lista da seção 4 é o critério de aceite usado para conferir se a aplicação do kit numa máquina
nova criou exatamente os arquivos esperados (nem mais, nem menos, fora dos módulos não pedidos).
