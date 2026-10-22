#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"

VENV_PYTHON="./venv/bin/python"
PORT=8080
URL="http://127.0.0.1:${PORT}"

# -------------------------------------------------------
# 1. venv check
# -------------------------------------------------------
if [ ! -f "$VENV_PYTHON" ]; then
    echo "[ERROR] venv not found. Run ./setup.sh first."
    exit 1
fi

# -------------------------------------------------------
# 2. Open browser after delay (background)
# -------------------------------------------------------
(
    sleep 2
    if command -v xdg-open &> /dev/null; then
        xdg-open "$URL"          # Linux
    elif command -v open &> /dev/null; then
        open "$URL"              # macOS
    fi
) &

# -------------------------------------------------------
# 3. Start server
# -------------------------------------------------------
echo "[start] water_STT Manager: $URL"
"$VENV_PYTHON" manager.py --port "$PORT"
