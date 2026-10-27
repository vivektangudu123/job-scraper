#!/bin/bash
# Installs the daily 08:30 schedule via macOS launchd.
# Run once:  ./install_schedule.sh
# Remove:    ./install_schedule.sh uninstall
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LABEL="com.optimized.jobscraper"
DEST="$HOME/Library/LaunchAgents/$LABEL.plist"

if [[ "${1:-}" == "uninstall" ]]; then
    launchctl unload "$DEST" 2>/dev/null || true
    rm -f "$DEST"
    echo "Removed daily schedule ($LABEL)."
    exit 0
fi

mkdir -p "$HOME/Library/LaunchAgents"
# Substitute the real project path into the plist template.
sed "s|__PROJECT_DIR__|$DIR|g" "$DIR/com.optimized.jobscraper.plist" > "$DEST"

chmod +x "$DIR/run_daily.sh"
launchctl unload "$DEST" 2>/dev/null || true
launchctl load "$DEST"

echo "Installed. The scraper will run every day at 08:30."
echo "  Schedule file: $DEST"
echo "  Logs:          $DIR/data/cron.log"
echo "Run now to test: ./run_daily.sh"
