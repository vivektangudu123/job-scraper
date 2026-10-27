#!/bin/bash
# Daily job scraper runner — used by the launchd schedule (and runnable by hand).
# Logs each run to data/cron.log so you can see what happened.
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"
mkdir -p data

echo "===== $(date '+%Y-%m-%d %H:%M:%S') =====" >> data/cron.log
"$DIR/venv/bin/python" "$DIR/run.py" --all >> data/cron.log 2>&1
echo "" >> data/cron.log
