# LEIA-PRIMEIRO — manual para a IA aplicar este kit (v3)

Você (a IA) está lendo isto porque alguém pediu "aplique o kit de <este repositório>".
Siga na ordem. Não invente outro método.

**De onde vêm os arquivos**: `https://raw.githubusercontent.com/andersenvieira/claude-kit/<ref>/<caminho>`.
A v3 está em teste no branch `v3`: use `<ref>` = `v3`. A versão anterior estável é `main` (v2.3);
versões antigas pelas tags (`v1`, `v1.1`...).

## 1. Onde você está
- **Claude Code** (Linux/macOS `~/.claude`, Windows `%USERPROFILE%\.claude`): aplique tudo abaixo.
- **Claude Code web**: mesma pasta `~/.claude`; avise que o ambiente pode ser apagado.
- **Chat do claude.ai, sem Claude Code**: não crie arquivo. Entregue só o texto de
  `nucleo/preferencias-claude-ai.md` para o dono colar nas preferências.
Na dúvida, pergunte antes de criar qualquer arquivo.

## 2. Regras
- Crie cada arquivo com suas próprias ferramentas (Write/Edit). Não há script de instalação.
- **Backup**: antes de sobrescrever um arquivo que já existe, copie para `<arquivo>.bak-AAAAMMDD`.
- **"Regras desta máquina"**: seção local do `~/.claude/CLAUDE.md`. Preserve-a inteira ao mesclar.
  Só a pergunta da seção 4 pode criá-la ou acrescentar nela, com ok do dono.
- **Hooks e bypass**: só com ok do dono, mostrando o nome antes (ver `settings.md`).
- **Peças da v2.3 instaladas** que a v3 não tem mais (skills `executar`, `economia`;
  agentes `implementador`, `mecanico`; comando `economia`; hooks `fiscal-economia`, `titulo-conversa`;
  `~/.claude/bin/cerebro*.py`, `mapa.py`, `drill.py`; skills v3 antigas `brainstorm`, `grill`, `entrega`, `debug`;
  agente `explorador`): liste para o dono e mova para `~/.claude/v2-arquivado/` só com ok. Não apague.
- **Estado dos projetos da v2.3** (`docs/ESTADO_*.md`): rode `python3 ~/.claude/kit/kit.py migrar` e mostre ao dono
  o que seria criado. Só rode com `--aplicar` depois do ok. Os arquivos antigos ficam onde estão.

## 3. Ordem
1. Leia `VERSAO` e guarde o número.
2. Mescle `nucleo/CLAUDE.md` no `~/.claude/CLAUDE.md` (crie se não existir), preservando "Regras desta máquina".
3. Copie `skills/*` para `~/.claude/skills/` (uma pasta por skill, com os arquivos auxiliares).
4. Copie `agents/*.md` para `~/.claude/agents/`.
5. Copie `commands/*.md` para `~/.claude/commands/`.
6. Copie `kit/*` para `~/.claude/kit/` (o comando `kit` e a explicação `COMANDOS.md`).
7. Com Python 3.7+ (`python3 --version`, `py --version` ou `python --version`): copie `hooks/*.py`
   para `~/.claude/hooks/` e ligue no `settings.json` conforme `settings.md`. Sem Python, pule e avise.
8. Faça a pergunta da seção 4 se couber.
9. Grave a versão em `~/.claude/kit-versao`.
10. Liste ao dono: arquivos criados, backups, peças antigas arquivadas ou mantidas, hooks pendentes de ok.

## 4. Regras desta máquina (1ª vez)
Quando não existe `~/.claude/kit-versao` ou o dono disse "refaça a entrevista". Pergunte numa rodada,
com a resposta proposta em cada item (o dono pode responder "ok"):
1. Nome do dono (proposto de `git config user.name`).
2. Fuso (proposto do relógio do sistema).
3. Quem aprova o que é arriscado (proposto: só o dono).
4. Pasta dos projetos (proposta: `~/dev` ou onde houver pastas com `.git`) e se há produção nesta máquina.
Grave uma linha por resposta em `## Regras desta máquina`, no fim do `~/.claude/CLAUDE.md`.
Com a resposta 4, crie `~/.config/kit/config.json` (formato em `kit/COMANDOS.md`): `dev` = pasta dos projetos,
`prod` = pasta-mãe dos sites em produção ou `""`. Depois rode `kit projetos` e mostre o mapa ao dono.
Nunca grave essas respostas no repositório do kit: ele é público.

## 5. Arquivos que o kit cria
```
~/.claude/CLAUDE.md
~/.claude/kit-versao
~/.claude/agents/analista.md
~/.claude/agents/arquiteto.md
~/.claude/agents/dev-back.md
~/.claude/agents/dev-front.md
~/.claude/agents/devops.md
~/.claude/agents/qa.md
~/.claude/agents/revisor-seg.md
~/.claude/skills/depuracao/SKILL.md
~/.claude/skills/desenvolvimento/SKILL.md
~/.claude/skills/engenharia-segura/SKILL.md
~/.claude/skills/frontend/SKILL.md
~/.claude/skills/pentest-professor/SKILL.md
~/.claude/skills/pentest-professor/camadas-e-metodologia.md
~/.claude/skills/pentest-professor/laboratorio.md
~/.claude/skills/pentest-professor/relatorio.md
~/.claude/skills/planejamento/SKILL.md
~/.claude/skills/requisitos/SKILL.md
~/.claude/skills/retomada/SKILL.md
~/.claude/commands/kit-enviar.md
~/.claude/kit/COMANDOS.md
~/.claude/kit/kit.py
~/.claude/kit/kit_projetos.py
~/.claude/kit/kit_situacao.py
~/.claude/hooks/aviso-risco.py          (se houver Python)
~/.claude/hooks/comando-ditado.py       (se houver Python)
~/.claude/hooks/guarda-fluxo.py         (se houver Python)
~/.claude/hooks/guarda-producao.py      (se houver Python)
~/.claude/hooks/projeto-citado.py       (se houver Python)
~/.claude/hooks/situacao-em-dia.py      (se houver Python)
```
Esta lista é conferida pelo teste `testes/teste-kit-estrutura.py`: nem mais, nem menos.

## 6. Modelo de CI (opcional)
`modelos/ci/` tem um workflow de segurança para projetos Laravel. Só copie para um projeto se o dono pedir.
