#!/usr/bin/env bash
# Install two background jobs (macOS launchd agents, your user only):
#   com.chesscoach.nightly : runs `bash run.sh --nightly` every day at 05:30 (or when the Mac next wakes)
#   com.chesscoach.server  : keeps the phone app reachable on your Wi-Fi whenever you're logged in
# Usage: bash install_nightly.sh            install / update
#        bash install_nightly.sh --remove   remove both jobs
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"
AGENTS="$HOME/Library/LaunchAgents"
UIDN="$(id -u)"
NIGHTLY="com.chesscoach.nightly"; SERVER="com.chesscoach.server"

unload() { launchctl bootout "gui/$UIDN/$1" 2>/dev/null || launchctl unload "$AGENTS/$1.plist" 2>/dev/null || true; }

if [ "${1:-}" = "--remove" ]; then
  unload "$NIGHTLY"; unload "$SERVER"
  rm -f "$AGENTS/$NIGHTLY.plist" "$AGENTS/$SERVER.plist"
  echo "Removed the nightly job and the always-on server."
  exit 0
fi

case "$ROOT" in
  "$HOME/Documents"*|"$HOME/Desktop"*|"$HOME/Downloads"*)
    echo "This folder is inside Documents, Desktop or Downloads, which macOS protects from background jobs."
    echo "Background jobs there usually fail with 'Operation not permitted'. Move the folder first, e.g.:"
    echo "    mv \"$ROOT\" \"$HOME/chess-coach\" && cd \"$HOME/chess-coach\" && bash install_nightly.sh"
    echo "(Or, at your own risk, give /bin/bash Full Disk Access in System Settings > Privacy & Security.)"
    if [ "${1:-}" != "--anyway" ]; then exit 1; fi
    ;;
esac
if [ ! -x .venv/bin/python ] || [ ! -f app/data/stats.json ]; then echo "Run bash run.sh once first."; exit 1; fi

mkdir -p "$AGENTS" logs
.venv/bin/python - "$ROOT" "$AGENTS" <<'PY'
import plistlib, sys
root, agents = sys.argv[1], sys.argv[2]
jobs = {
    "com.chesscoach.nightly": {
        "Label": "com.chesscoach.nightly",
        "ProgramArguments": ["/bin/bash", f"{root}/run.sh", "--nightly"],
        "WorkingDirectory": root,
        "StartCalendarInterval": {"Hour": 5, "Minute": 30},
        "StandardOutPath": f"{root}/logs/nightly.log",
        "StandardErrorPath": f"{root}/logs/nightly.log",
        "EnvironmentVariables": {"PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"},
    },
    "com.chesscoach.server": {
        "Label": "com.chesscoach.server",
        "ProgramArguments": [f"{root}/.venv/bin/python", "-u", f"{root}/pipeline/serve.py"],
        "WorkingDirectory": root,
        "RunAtLoad": True,
        "KeepAlive": True,
        "StandardOutPath": f"{root}/logs/server.log",
        "StandardErrorPath": f"{root}/logs/server.log",
    },
}
for label, job in jobs.items():
    with open(f"{agents}/{label}.plist", "wb") as f:
        plistlib.dump(job, f)
PY
for J in "$NIGHTLY" "$SERVER"; do
  unload "$J"
  launchctl bootstrap "gui/$UIDN" "$AGENTS/$J.plist" 2>/dev/null || launchctl load -w "$AGENTS/$J.plist"
done
echo "Installed. New games are analysed every day at 05:30 (or when your Mac next wakes)."
echo "The app stays reachable on your Wi-Fi while you're logged in. Open on your phone:"
.venv/bin/python -c "import sys; sys.path.insert(0, 'pipeline'); import serve; [print('   ', u) for u in serve.phone_url(8765)]" \
  || echo "   (see logs/server.log for the address)"
echo "If macOS asks whether Python may accept incoming connections, click Allow."
