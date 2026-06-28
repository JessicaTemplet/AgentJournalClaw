#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$SCRIPT_DIR/.venv"
ENV_FILE="$SCRIPT_DIR/.env"
CRON_MARKER="# agent-journal"

echo ""
echo "agent-journal setup"
echo "-------------------"

# python check
if ! command -v python3 &>/dev/null; then
  echo "error: python3 not found. install python 3.10+ and try again."
  exit 1
fi

PY_VERSION=$(python3 -c "import sys; print(sys.version_info.minor)")
if [ "$PY_VERSION" -lt 10 ]; then
  echo "error: python 3.10+ required (found 3.$PY_VERSION)"
  exit 1
fi

# virtualenv
echo ""
echo "creating virtualenv..."
python3 -m venv "$VENV"
"$VENV/bin/pip" install --quiet --upgrade pip
"$VENV/bin/pip" install --quiet filelock python-dotenv
echo "done"

# vault path
echo ""
if [ -f "$ENV_FILE" ]; then
  source "$ENV_FILE"
  echo "existing config found. vault path: ${VAULT_PATH:-not set}"
  read -rp "keep this path? [Y/n]: " keep
  if [[ "${keep,,}" == "n" ]]; then
    unset VAULT_PATH
  fi
fi

if [ -z "${VAULT_PATH:-}" ]; then
  read -rp "obsidian vault path (e.g. /home/you/Obsidian/vault): " VAULT_PATH
  VAULT_PATH="${VAULT_PATH/#\~/$HOME}"
fi

if [ ! -d "$VAULT_PATH" ]; then
  echo "warning: directory not found: $VAULT_PATH"
  read -rp "create it now? [Y/n]: " create_vault
  if [[ "${create_vault,,}" != "n" ]]; then
    mkdir -p "$VAULT_PATH/daily-notes"
    echo "created $VAULT_PATH/daily-notes"
  else
    echo "ok, make sure the directory exists before entries are written"
  fi
else
  mkdir -p "$VAULT_PATH/daily-notes"
fi

# cron interval
read -rp "journal flush interval in minutes [30]: " CRON_INTERVAL
CRON_INTERVAL="${CRON_INTERVAL:-30}"

# approach selection
echo ""
echo "capture approach:"
echo "  1) session watcher  - reads openclaw .jsonl file directly (recommended)"
echo "  2) proxy harness    - sits between telegram and openclaw (backup)"
echo "  3) both             - install both, use watcher by default"
read -rp "choice [1]: " APPROACH
APPROACH="${APPROACH:-1}"

# openclaw / proxy config
OPENCLAW_URL="http://localhost:8080"
PROXY_PORT="8081"
ANTHROPIC_API_KEY=""

if [[ "$APPROACH" == "2" || "$APPROACH" == "3" ]]; then
  read -rp "openclaw url [http://localhost:8080]: " OPENCLAW_URL
  OPENCLAW_URL="${OPENCLAW_URL:-http://localhost:8080}"
  read -rp "proxy listen port [8081]: " PROXY_PORT
  PROXY_PORT="${PROXY_PORT:-8081}"
fi

read -rp "anthropic api key for summarization (optional, press enter to skip): " ANTHROPIC_API_KEY

# write .env
cat > "$ENV_FILE" <<EOF
VAULT_PATH=$VAULT_PATH
CRON_INTERVAL=$CRON_INTERVAL
LOG_FILE=/tmp/journal_cron.log
OPENCLAW_URL=$OPENCLAW_URL
PROXY_PORT=$PROXY_PORT
SUMMARIZE=false
ANTHROPIC_API_KEY=$ANTHROPIC_API_KEY
POLL_INTERVAL=1.0
EOF
echo "config written to .env"

# make scripts executable
chmod +x "$SCRIPT_DIR/cron_trigger.sh"

# patch cron_trigger.sh with actual paths
TRIGGER="$SCRIPT_DIR/cron_trigger.sh"
sed -i "s|SCRIPT_DIR=.*|SCRIPT_DIR=\"$SCRIPT_DIR\"|" "$TRIGGER"

# install cron job
CRON_CMD="*/$CRON_INTERVAL * * * * $SCRIPT_DIR/cron_trigger.sh >> /tmp/journal_cron.log 2>&1 $CRON_MARKER"

if crontab -l 2>/dev/null | grep -q "$CRON_MARKER"; then
  echo ""
  echo "cron job already exists, updating..."
  ( crontab -l 2>/dev/null | grep -v "$CRON_MARKER"; echo "$CRON_CMD" ) | crontab -
else
  echo ""
  echo "installing cron job (every $CRON_INTERVAL min)..."
  ( crontab -l 2>/dev/null; echo "$CRON_CMD" ) | crontab -
fi
echo "cron job installed"

# smoke test
echo ""
echo "running smoke test..."
cd "$SCRIPT_DIR"
"$VENV/bin/python" - <<'PYEOF'
import sys, json
sys.path.insert(0, ".")
from journal_state import append_event, get_unwritten, mark_written

append_event("task", "init smoke test", ["setup"])
pending = get_unwritten()
assert len(pending) >= 1, "no pending entries found after append"
mark_written(pending[-1]["ts"])
remaining = get_unwritten()
assert len(remaining) == 0 or remaining[-1]["content"] != "init smoke test", \
    "mark_written did not clear the test entry"
print("state file read/write: ok")
PYEOF

echo ""
echo "all done"
echo ""

if [[ "$APPROACH" == "1" || "$APPROACH" == "3" ]]; then
  echo "to find your openclaw session file:"
  echo "  find ~ /var/lib /opt -name '*.jsonl' 2>/dev/null | grep -i session | head -20"
  echo ""
  echo "then start the session watcher:"
  echo "  $VENV/bin/python $SCRIPT_DIR/session_watcher.py --session <path>"
  echo "  # or auto-detect most recent:"
  echo "  $VENV/bin/python $SCRIPT_DIR/session_watcher.py --auto"
  echo ""
fi

if [[ "$APPROACH" == "2" || "$APPROACH" == "3" ]]; then
  echo "to start the proxy harness:"
  echo "  $VENV/bin/python $SCRIPT_DIR/proxy_harness.py"
  echo "  then point your telegram bot at http://localhost:$PROXY_PORT"
  echo ""
fi

echo "cron job flushes to obsidian every $CRON_INTERVAL min automatically"
echo "manual flush: $VENV/bin/python $SCRIPT_DIR/journal_writer.py"
echo "cron log:     tail -f /tmp/journal_cron.log"
echo ""
