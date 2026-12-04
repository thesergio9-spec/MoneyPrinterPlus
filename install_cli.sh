#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if ! command -v python3 >/dev/null 2>&1; then
  echo "ERROR: python3 no encontrado. Instálalo antes de continuar." >&2
  exit 1
fi

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "ERROR: ffmpeg no encontrado. Instálalo con: apt-get install -y ffmpeg" >&2
  exit 1
fi

if [ ! -d "$SCRIPT_DIR/venv" ]; then
  echo "Creando entorno virtual en $SCRIPT_DIR/venv..."
  python3 -m venv "$SCRIPT_DIR/venv"
fi

TMP_REQS="$(mktemp)"
trap 'rm -f "$TMP_REQS"' EXIT
grep -vE '^(wxPython|pyaudio|azure-cognitiveservices-speech)([=<>!~].*)?$' "$SCRIPT_DIR/requirements.txt" > "$TMP_REQS"
echo "edge-tts" >> "$TMP_REQS"

UV_BIN=""
if command -v uv >/dev/null 2>&1; then
  UV_BIN="$(command -v uv)"
elif [ -x "$HOME/.local/bin/uv" ]; then
  UV_BIN="$HOME/.local/bin/uv"
fi

if [ -n "$UV_BIN" ]; then
  echo "Instalando dependencias con uv ($UV_BIN)..."
  "$UV_BIN" pip install --python "$SCRIPT_DIR/venv/bin/python" -r "$TMP_REQS"
else
  echo "Instalando dependencias con pip..."
  "$SCRIPT_DIR/venv/bin/python" -m pip install --upgrade pip -q
  "$SCRIPT_DIR/venv/bin/python" -m pip install -r "$TMP_REQS"
fi

if [ ! -f "$SCRIPT_DIR/config/config.yml" ] && [ -f "$SCRIPT_DIR/config/config.example.yml" ]; then
  cp "$SCRIPT_DIR/config/config.example.yml" "$SCRIPT_DIR/config/config.yml"
  echo "Creado config/config.yml desde config/config.example.yml"
fi

echo ""
echo "Instalación headless completada."
echo "Siguiente paso para agentes/usuarios:"
echo "  $SCRIPT_DIR/venv/bin/python $SCRIPT_DIR/cli.py doctor --json"
