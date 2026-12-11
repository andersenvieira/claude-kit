# claude-kit

Kit de trabalho com o Claude Code: um núcleo curto (`CLAUDE.md`), um time de agentes com papéis
travados, skills carregadas só quando precisa e dois hooks de segurança que não pesam no contexto.

O dono traz a ideia; o time (analista, devs, qa, devops) planeja, programa, testa e revisa.
As skills seguem as fases: `planejamento`, `requisitos`, `desenvolvimento`, `depuracao` e `retomada`.

O estado de cada projeto fica em `docs/situacao.md` (índice curto) e `docs/frentes/<nome>.md`. Basta citar o
projeto pelo nome ou apelido: um hook acrescenta uma linha com as pastas e onde está o que falta. Comandos em `kit/COMANDOS.md`.

- Aplicar: mande para a IA "aplique o kit de github.com/andersenvieira/claude-kit" e ela segue `LEIA-PRIMEIRO.md`.
- Chat do claude.ai, sem Claude Code: cole o texto de `nucleo/preferencias-claude-ai.md` nas preferências.
- Testes: `python3 testes/rodar.py`.

Histórico em `CHANGELOG.md`. Versões antigas ficam nas tags e no branch `main`. Público e sem segredo.
