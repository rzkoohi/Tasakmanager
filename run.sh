#!/usr/bin/env bash
# Team Task Manager - one-command launcher (Linux/macOS)
set -e
cd "$(dirname "$0")"
export PYTHONUTF8=1
export PORT="${PORT:-5005}"
python3 -m pip install -r requirements.txt --quiet --disable-pip-version-check
exec python3 app.py
