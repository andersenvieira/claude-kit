#!/usr/bin/env bash
# Lançador Linux/macOS do preparador guiado (preparar.py).
# Não embute URL fixa com dono: em uso fora do clone exige KIT_REPO_URL=https://...
set -euo pipefail

garantir_pacotes_linux() {
  local precisa=("$@")
  local faltam=()
  local cmd
  for cmd in "${precisa[@]}"; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
      faltam+=("$cmd")
    fi
  done
  if [ "${#faltam[@]}" -eq 0 ]; then
    return 0
  fi
  echo "Faltam pacotes necessários: ${faltam[*]}" >&2
  if [ "$(uname -s)" = "Linux" ] && command -v apt-get >/dev/null 2>&1 && command -v sudo >/dev/null 2>&1 && [ -t 0 ] && [ -t 1 ]; then
    printf "Instalar via sudo apt-get? [s/N]: " >&2
    local resp=""
    read -r resp || true
    case "$resp" in
      s|S|sim|SIM)
        sudo apt-get update && sudo apt-get install -y "${faltam[@]}"
        ;;
      *)
        echo "Rode antes: sudo apt update && sudo apt install -y ${faltam[*]}" >&2
        exit 1
        ;;
    esac
  else
    echo "Rode antes: sudo apt update && sudo apt install -y ${faltam[*]}" >&2
    exit 1
  fi
}

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -f "$SCRIPT_DIR/preparar.py" ] && [ ! -L "$SCRIPT_DIR/preparar.py" ]; then
  garantir_pacotes_linux python3
  exec python3 -X utf8 "$SCRIPT_DIR/preparar.py" "$@"
fi

garantir_pacotes_linux python3 git curl

REPO_URL="${KIT_REPO_URL:-}"
case "$REPO_URL" in
  https://*) ;;
  *)
    echo "Erro: defina KIT_REPO_URL começando com https:// quando rodar este script fora do clone." >&2
    exit 1
    ;;
esac
case "$REPO_URL" in
  *[[:space:]\"\']*)
    echo "Erro: KIT_REPO_URL contém espaços ou aspas não permitidos." >&2
    exit 1
    ;;
esac

CANAL="${KIT_CANAL:-v4}"
case "$CANAL" in
  -*)
    echo "Erro: KIT_CANAL inválido." >&2
    exit 1
    ;;
  *[!A-Za-z0-9_.-]*)
    echo "Erro: KIT_CANAL contém caracteres não permitidos." >&2
    exit 1
    ;;
esac

DESTINO="${KIT_DIR:-$HOME/claude-kit}"
if [ -L "$DESTINO" ]; then
  echo "Erro: pasta destino não pode ser link simbólico ($DESTINO)." >&2
  exit 1
fi
if [ ! -d "$DESTINO/.git" ]; then
  git clone -b "$CANAL" -- "$REPO_URL" "$DESTINO"
fi
if [ -L "$DESTINO/preparar.py" ] || [ ! -f "$DESTINO/preparar.py" ]; then
  echo "Erro: preparar.py ausente ou link simbólico em $DESTINO." >&2
  exit 1
fi

exec python3 -X utf8 "$DESTINO/preparar.py" "$@"
