#!/usr/bin/env bash
set -euo pipefail

# Entra no diretório _app/ independentemente de onde o script foi chamado
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

VENV_DIR="$SCRIPT_DIR/.venv"

# Cria o ambiente virtual local na primeira execução
if [ ! -d "$VENV_DIR" ]; then
  echo "[estudos] Criando ambiente virtual em _app/.venv..."
  python3 -m venv "$VENV_DIR"
fi

# Instala dependências caso FastAPI ainda não esteja disponível no .venv
if ! "$VENV_DIR/bin/python" -c "import fastapi, uvicorn" >/dev/null 2>&1; then
  echo "[estudos] Instalando dependências de requirements.txt..."
  "$VENV_DIR/bin/pip" install -r requirements.txt
fi

echo "[estudos] Iniciando servidor em http://127.0.0.1:8000"
exec "$VENV_DIR/bin/uvicorn" backend.main:app --host 127.0.0.1 --port 8000 --reload
