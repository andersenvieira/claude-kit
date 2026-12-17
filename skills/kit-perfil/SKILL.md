---
name: kit-perfil
description: Cria ou atualiza o perfil desta máquina (apelido, quem opera, quem aprova, serviços e portas), só com ok.
disable-model-invocation: true
---
O perfil é local: nasce nesta máquina e nunca vai para o repositório. Só o `perfil.py` escreve nele.
1. Rode `python3 ~/.claude/kit/perfil.py` (no Windows, `py`), sem `--gravar`. Ele só lê e mostra a proposta; não grava nada.
2. Mostre ao dono o que veio, em português simples. Linha `[omitido]` é segredo ou endereço que o filtro escondeu: não tente recuperar.
3. Pergunte (AskUserQuestion), uma pergunta por vez, a recomendada primeiro: o apelido da máquina, quem opera e quem aprova (aprovador único que libera produção, deploy, senha, apagar). Depois pergunte se grava.
4. Com ok: rode de novo com `--apelido "<x>" --operador "<y>" --aprovador "<z>" --gravar`. Já existe perfil: o script salva a proposta em `~/.claude/local/perfil-proposto.md` e mostra a diferença; só use `--substituir` se o dono pedir (ele guarda cópia `.bak`).
5. Se o dono quiser trazer as regras e os projetos que já existem aqui, use `--resumo` na simulação e mostre o resultado antes de gravar.
6. Mostre ao dono o comando que dá o nome da máquina às sessões remotas, o mesmo no Windows e no Linux: `claude remote-control --name "<apelido>"` (o `perfil.py` já escreve a linha pronta). Quem roda é o dono, no terminal dele: não rode, não renomeie sessão e não crie hook de título.
7. Diga o que foi gravado e onde. Nunca copie o perfil para uma pasta de projeto nem para o repositório.
Termine com a próxima ação recomendada.
