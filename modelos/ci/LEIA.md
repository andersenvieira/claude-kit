# Modelo de CI: seg-laravel.yml

Copiar para `.github/workflows/seg.yml` do app Laravel (ainda NÃO copiado para nenhum repositório).
Jobs: `composer-audit`, `npm-audit` (só com package-lock.json), `testes` (PHP 8.4, SQLite em memória), `gitleaks` (contêiner oficial, sem gitleaks-action).

## Testes que ainda falham
Testes toleram falha enquanto a variável de repositório `TESTES_CONTINUE_ON_ERROR` for `true`. Remover quando as falhas forem zeradas.

## Pendências antes de publicar
Fixar por SHA (hoje só tags). Linhas marcadas `# TODO-SHA` em `seg-laravel.yml`:
- linha 22: `- uses: actions/checkout@v4 # TODO-SHA: fixar por SHA antes de publicar`
- linha 23: `- uses: shivammathur/setup-php@v2 # TODO-SHA: fixar por SHA antes de publicar`
- linha 33: `- uses: actions/checkout@v4 # TODO-SHA: fixar por SHA antes de publicar`
- linha 51: `- uses: actions/checkout@v4 # TODO-SHA: fixar por SHA antes de publicar`
- linha 52: `- uses: shivammathur/setup-php@v2 # TODO-SHA: fixar por SHA antes de publicar`
- linha 65: `- uses: actions/checkout@v4 # TODO-SHA: fixar por SHA antes de publicar`
- A imagem do gitleaks usa `:latest`; fixar por tag/digest também.
