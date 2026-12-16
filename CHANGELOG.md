# CHANGELOG

## 4.0-beta.1
Primeira versão do pacote 4.0 (branch `v4`, em teste).
- `instalar.py`: simula por padrão, `--aplicar`, backup, `--voltar`, trava de hash de `rules/` e `local/`, teste dos
  hooks, hooks acrescentados sem duplicar. Lista fechada em `MANIFESTO.txt`.
- Núcleo portátil: `CLAUDE.md` sem a parte da máquina (vai para `rules/maquina.md` pelo `/kit-perfil`).
- `perfil.py` e skill `/kit-perfil`: perfil local da máquina, só leitura, grava só com ok.
- `kit_versao_aviso.py` e skill `/kit-atualizar`: aviso de versão nova sem atrasar a abertura da sessão.
- Windows: hooks chamados direto pelo Python (sem shell Unix), `aviso-risco` cobre PowerShell e CMD.
  Não testado em Windows real.
- Freio de contexto com padrão de 55 min e 100.000 tokens (sem variável de ambiente na linha do hook).
- Correções da revisão (ainda antes da primeira publicação):
  - `kit_versao_aviso.py`: a busca de versão tem prazo TOTAL de 3 s (também contra servidor que manda 1 byte por
    segundo) e o cache é marcado antes da rede, para a sessão seguinte não disparar outro processo.
  - `aviso-risco.py`: mais casos reais cobertos (Linux e PowerShell, AD/domínio) e menos falso bloqueio: só vale
    o comando em posição de comando, não texto de `echo`, `grep`, mensagem de commit ou heredoc. Não é proteção
    contra injeção ou contra quem quer burlar; é rede de segurança contra o erro comum.
  - `instalar.py`: recusa pasta-pai que seja link; confere também `memory/` na trava de hash; `--voltar` só simula
    (`--voltar --aplicar` desfaz) e confere o manifesto do backup, o hash e o modo dos arquivos; não substitui
    `CLAUDE.md` que não seja do kit; trava contra duas instalações ao mesmo tempo; acrescenta negações de leitura
    de `.env` e `~/.ssh` em `permissions.deny`.
  - `guarda-docs.py`: pede ok do dono para editar `settings.json` e hooks instalados.
  - `/kit-atualizar`: baixa (`fetch`), mostra o que muda e só roda o instalador depois do ok.
