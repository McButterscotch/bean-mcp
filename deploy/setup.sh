#!/usr/bin/env bash
# One-time setup on Ubuntu (WSL or your server). Run from anywhere: bash deploy/setup.sh
set -euo pipefail
cd "$(dirname "$0")/.."

sudo apt-get update
sudo apt-get install -y python3-venv sqlite3

python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

if [ ! -f shop.db ]; then
    .venv/bin/python seed.py
fi
chmod +x run.sh
echo "Done. Test with:  ./run.sh   (it waits silently for MCP messages on stdin; Ctrl+C to stop)"