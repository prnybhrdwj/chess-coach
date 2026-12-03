#!/usr/bin/env bash
# Serve the Chess Coach app on your home Wi-Fi and print the address (and a QR code) for your phone.
# Ctrl-C stops it. For an always-on server that starts with your Mac: bash install_nightly.sh
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -f app/data/stats.json ]; then echo "No app data yet. Run: bash run.sh"; exit 1; fi
exec .venv/bin/python pipeline/serve.py "$@"
