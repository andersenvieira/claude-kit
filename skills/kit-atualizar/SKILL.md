---
name: kit-atualizar
description: Atualiza o kit nesta máquina a partir do repositório (mostra o que muda e só aplica com ok). Use quando o dono disser "atualiza o kit".
---
Atualiza só o kit. Nada fora da lista do kit muda, e o perfil local (`~/.claude/rules/maquina.md` e `~/.claude/local/`) fica como está.
O clone baixado traz código novo (instalador e hooks). Por isso nada dele roda antes de o dono ver o que muda e dar ok.
1. Descubra a pasta do clone em `~/.claude/kit/clone` e o canal em `~/.claude/kit/canal` (`v4` ou `main`). Falta o arquivo: pergunte ao dono onde está o clone e não siga sem isso.
2. Rode só `git -C <clone> fetch` (baixa sem aplicar nem rodar nada). Falhou ou há mudança local no clone: mostre o erro em 1 linha e pare.
3. Mostre sem executar nada do clone: a versão instalada (`~/.claude/kit-versao`) e a nova (`git -C <clone> show origin/<canal>:VERSAO`), o que mudou no `CHANGELOG.md` em poucas linhas simples (`git show origin/<canal>:CHANGELOG.md`) e a lista de arquivos que mudam (`git -C <clone> diff --stat HEAD origin/<canal>`). Se mudou `instalar.py`, `settings.md` ou algo em `hooks/`, diga isso em destaque.
   Anote o hash mostrado: `git -C <clone> rev-parse origin/<canal>`.
4. Pergunte (AskUserQuestion): baixar e simular? Diga que a simulação já roda o instalador novo. Recomendada primeiro. Sem ok, pare aqui.
5. Com ok: `git -C <clone> merge --ff-only <hash mostrado>`, nunca `pull` (traria commit que o dono não viu) (canal certo; se o branch for outro, avise e pare). Depois rode `python3 <clone>/instalar.py` SEM `--aplicar` (no Windows, `py`) e mostre a simulação: o que cria, o que substitui, os hooks e as regras de negação que acrescenta.
6. Pergunte (AskUserQuestion): aplicar agora? Recomendada primeiro. Sem ok, pare aqui.
7. Com ok: rode o mesmo comando com `--aplicar` (o `aviso-risco` confirma na tela). Depois rode `python3 ~/.claude/hooks/kit_versao_aviso.py --verificar` para atualizar o aviso de versão.
8. Diga o que mudou, a versão nova e como voltar: `python3 <clone>/instalar.py --voltar` mostra o que seria desfeito e `python3 <clone>/instalar.py --voltar --aplicar` desfaz. Se o instalador parou por erro, não tente de novo por outro caminho: mostre a mensagem e devolva ao dono.
Termine com a próxima ação recomendada (abrir uma sessão nova para os hooks novos valerem).
