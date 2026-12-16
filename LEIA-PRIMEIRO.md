# LEIA-PRIMEIRO

Este kit se instala com o script, não à mão. O caminho padrão é o `instalar.py` (veja o `README.md`):

1. Rode sem `--aplicar` e leia o que ele mostra. Nada muda nessa etapa.
2. Mostre o resumo ao dono (o que cria, o que substitui, os hooks que acrescenta) e espere o ok.
3. Rode com `--aplicar`. Se algo der errado: `--voltar` (só mostra o que desfaria) e `--voltar --aplicar` (desfaz).
4. Abra uma sessão nova e rode `/kit-perfil` para criar o perfil desta máquina.

Regras para a IA que aplicar:
- Não edite `~/.claude` à mão quando o instalador existir. Não use `--aplicar` sem o ok do dono.
- Nunca escreva em `rules/` nem em `local/`: só o `kit/perfil.py`, depois do ok, escreve ali.
- Se o `CLAUDE.md` da máquina não é o do kit (sem `<!-- claude-kit` na primeira linha) ou tem a seção "Regras desta
  máquina", o instalador não o substitui e avisa. Nem o
  `/kit-perfil` nem o `perfil.py` tiram essa seção do `CLAUDE.md`: mover essas regras para `rules/maquina.md` é um
  passo manual, com backup e ok do dono. Faça com ele; depois rode o instalador de novo. Até lá o resto do kit
  é instalado e o `CLAUDE.md` fica como está.
- Falha do instalador: mostre a mensagem e devolva ao dono; não tente outro caminho.
- Sem Python 3.8 ou mais: o kit não se instala. Avise o dono.

Aplicar sem script (só se o instalador não puder rodar): cada arquivo listado no `MANIFESTO.txt` vai para o destino
indicado, com backup do que existir; os hooks entram no `settings.json` conforme o `settings.md`.
