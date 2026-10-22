#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"

echo "========================================================="
echo " water_STT Setup"
echo "========================================================="
echo

# -------------------------------------------------------
# 1. Python check
# -------------------------------------------------------
if ! command -v python3 &> /dev/null; then
    echo "[ERROR] python3 not found. Install Python 3.10+ first."
    echo "        Ubuntu: sudo apt install python3 python3-venv python3-pip"
    exit 1
fi
echo "[OK] $(python3 --version)"

# -------------------------------------------------------
# 2. venv create
# -------------------------------------------------------
VENV_PYTHON="./venv/bin/python"
VENV_PIP="./venv/bin/pip"

if [ -f "$VENV_PYTHON" ]; then
    echo "[OK] venv already exists."
else
    echo "[setup] Creating venv..."
    python3 -m venv venv
    echo "[OK] venv created."
fi

# -------------------------------------------------------
# 3. pip install
# -------------------------------------------------------
echo "[setup] Installing / updating packages..."
"$VENV_PYTHON" -m pip install --upgrade pip --quiet
"$VENV_PIP" install -r requirements.txt
echo "[OK] Packages installed."

# -------------------------------------------------------
# 4. ffmpeg check
# -------------------------------------------------------
FFMPEG_OK=0
[ -f "ffmpeg/linux/ffmpeg" ] && FFMPEG_OK=1
[ -f "ffmpeg/bin/ffmpeg" ]   && FFMPEG_OK=1
command -v ffmpeg &> /dev/null && FFMPEG_OK=1

if [ "$FFMPEG_OK" -eq 1 ]; then
    echo "[OK] ffmpeg found."
else
    echo "[WARN] ffmpeg not found."
    echo "       Install: sudo apt install ffmpeg"
    echo "       Or place binary in ffmpeg/linux/"
fi

# -------------------------------------------------------
# 5. ffmpeg/linux executable permission
# -------------------------------------------------------
if [ -f "ffmpeg/linux/ffmpeg" ]; then
    chmod +x ffmpeg/linux/ffmpeg
    [ -f "ffmpeg/linux/ffprobe" ] && chmod +x ffmpeg/linux/ffprobe
fi

# -------------------------------------------------------
# 6. Done
# -------------------------------------------------------
echo
echo "========================================================="
echo " Setup complete."
echo " Run ./server-run.sh to start."
echo "========================================================="
echo
