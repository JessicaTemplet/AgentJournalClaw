# agent-journal

Automatic daily journaling for AI agents (OpenClaw, Claude, etc.) that writes to Obsidian as you go.

Solves the core problem: the thing with session context can't self-trigger, and the things that self-trigger can't see the session. This sidesteps both entirely by capturing exchanges at the infrastructure level — the agent never has to do anything.

---

## How it works

```
option 1 (recommended): session watcher
  OpenClaw writes session .jsonl to disk as it always does
  session_watcher.py tails that file
  -> new lines arrive -> writes to ~/.journal_state.json

option 2 (backup): proxy harness
  Telegram -> proxy_harness.py -> OpenClaw
  every request and response passes through the proxy
  -> captures both sides -> writes to ~/.journal_state.json

both options:
  cron (every 30 min) -> journal_writer.py
  -> reads ~/.journal_state.json
  -> appends formatted entries to Obsidian daily note
```

The model never has to remember anything. It never has to call a function. It just runs normally and the capture layer handles everything.

---

## Setup

```bash
git clone https://github.com/JessicaTemplet/AgentJournalClaw.git
cd AgentJournalClaw
chmod +x init.sh
./init.sh
```

`init.sh` will ask which approach you want, collect the config it needs, install dependencies, set up the cron job, and run a smoke test.

---

## Files

| File | What it does |
|------|-------------|
| `journal_state.py` | Shared state bridge. Both capture approaches write here. Cron reads from here. |
| `journal_writer.py` | Reads pending state, appends formatted entries to Obsidian daily note. Called by cron. |
| `session_watcher.py` | **Primary approach.** Tails the OpenClaw .jsonl session file directly on disk. |
| `proxy_harness.py` | **Backup approach.** HTTP proxy between Telegram and OpenClaw. Intercepts every exchange. |
| `cron_trigger.sh` | Shell wrapper for cron. Runs journal_writer.py every N minutes. |
| `agent_hook.py` | Optional manual hook if you want the agent to log specific events explicitly. |
| `init.sh` | One-shot setup. |

---

## Option 1: Session watcher (recommended)

OpenClaw already writes every session exchange to a `.jsonl` file on disk. The watcher just tails it. No API calls, no visibility restrictions, no config changes to OpenClaw.

First, find your session file:

```bash
find ~ /var/lib /opt -name "*.jsonl" 2>/dev/null | grep -i session | head -20
```

Then start the watcher:

```bash
# specify the file directly
.venv/bin/python session_watcher.py --session ~/.openclaw/sessions/abc123.jsonl

# or auto-detect the most recently modified session file
.venv/bin/python session_watcher.py --auto
```

Run this once at the start of your session. Keep it running in a terminal tab or use `tmux` / `screen`. It will capture everything from that point forward.

To start it automatically on login, add to your `~/.bashrc` or create a systemd user service:

```bash
# ~/.bashrc addition (simple)
nohup /path/to/agent-journal/.venv/bin/python /path/to/agent-journal/session_watcher.py --auto \
  >> /tmp/journal_watcher.log 2>&1 &
```

---

## Option 2: Proxy harness (backup)

If the session file isn't accessible or the format doesn't parse cleanly, the proxy sits between Telegram and OpenClaw and captures both sides of every exchange at the HTTP level.

Set `OPENCLAW_URL` in `.env` to where OpenClaw actually listens, then:

```bash
.venv/bin/python proxy_harness.py
```

Point your Telegram bot / OpenClaw frontend at `http://localhost:8081` instead of directly at OpenClaw. Everything else works identically.

---

## Optional summarization

Both capture approaches can optionally run a cheap `claude-haiku` call on each exchange to produce a clean one-line summary instead of logging raw truncated text. Set in `.env`:

```env
SUMMARIZE=true
ANTHROPIC_API_KEY=sk-ant-...
```

Without this, entries look like:
```
- 09:14 -> user: can you help me draft the nda amendment covering...
- 09:14 -> agent: sure, here is a draft amendment no. 1 that covers...
```

With summarization:
```
- 09:14 -> drafted NDA amendment covering permitted disclosure categories
```

Haiku is cheap enough that running it on every exchange costs almost nothing.

---

## Obsidian output

Entries are appended to:

```
<vault>/daily-notes/YYYY/MM/YYYY-MM-DD.md
```

Example:

```markdown
# 2026-06-28

## Log

- 09:14 -> decided to use BGE-large for the demo pipeline
- 09:47 -> drafted NDA amendment covering permitted disclosure categories
- 11:02 checkmark closed HSH geometry wiring gap in retrieval path
- 13:30 -- session checkpoint
```

---

## Config reference

`.env` (created by `init.sh`):

```env
VAULT_PATH=/home/you/Obsidian/vault
CRON_INTERVAL=30
LOG_FILE=/tmp/journal_cron.log
OPENCLAW_URL=http://localhost:8080
PROXY_PORT=8081
SUMMARIZE=false
ANTHROPIC_API_KEY=
POLL_INTERVAL=1.0
```

---

## Manual flush

```bash
.venv/bin/python journal_writer.py
```

---

## Troubleshooting

**Session watcher: "no .jsonl files found"**
OpenClaw may store sessions in a non-standard path. Run the find command above, or check OpenClaw docs / config for the sessions directory.

**Session watcher: entries not appearing**
The watcher only captures from the point it starts. It does not backfill. Start it before your session begins.

**Proxy: agent not responding**
Check that `OPENCLAW_URL` in `.env` points to the right host and port. Confirm OpenClaw is running: `curl http://localhost:8080`.

**Cron runs but nothing appears in Obsidian**
Check `/tmp/journal_cron.log`. If it says "nothing to write", the watcher or proxy is not writing to the state file. Check `/tmp/journal_watcher.log` or the proxy terminal output.

**Entries appear but in the wrong file**
Check `VAULT_PATH` in `.env`. It should point to the vault root, not a subdirectory.

---

## Requirements

- Python 3.10+
- Linux (cron-based; macOS works with `launchd` as an alternative)
- Obsidian vault on the local filesystem
- `filelock`, `python-dotenv` (installed by `init.sh`)
- `anthropic` API key only if `SUMMARIZE=true`

---

## License

MIT
