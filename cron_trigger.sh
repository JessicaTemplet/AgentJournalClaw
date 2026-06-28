#!/usr/bin/env bash
# crontab entry is installed by init.sh
# to install manually:
#   (crontab -l 2>/dev/null; echo "*/30 * * * * /path/to/cron_trigger.sh >> /tmp/journal_cron.log 2>&1") | crontab -

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="$SCRIPT_DIR/.venv/bin/python"

if [ ! -f "$PYTHON" ]; then
  echo "[$(date -Iseconds)] error: venv not found at $SCRIPT_DIR/.venv -- run init.sh"
  exit 1
fi

echo "[$(date -Iseconds)] running journal write"
"$PYTHON" "$SCRIPT_DIR/journal_writer.py"
echo "[$(date -Iseconds)] done"
