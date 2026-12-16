---
name: kit-estado
description: Mostra onde fica um projeto, a situação dele e onde está o que falta. Só leitura.
disable-model-invocation: true
argument-hint: [projeto]
---
Só leitura: não grave nem altere arquivo, memória ou configuração.
Rode `python3 ~/.claude/kit/kit.py onde "<o projeto citado em $ARGUMENTS>"` (no Windows, `py` no lugar de `python3`) e mostre a linha que vier, em português simples.
Diga qual frente tem Falta aberto e onde (arquivo e linhas). Sem projeto em $ARGUMENTS: rode `python3 ~/.claude/kit/kit.py projetos` e pergunte qual.
Termo técnico novo: explique em poucas palavras. Termine com a próxima ação recomendada.
