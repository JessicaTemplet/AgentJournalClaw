import os
import sys
from datetime import datetime
from pathlib import Path
from dotenv import dotenv_values

from journal_state import get_unwritten, mark_written

_env = dotenv_values(Path(__file__).parent / ".env")
VAULT_PATH = Path(os.environ.get("VAULT_PATH", _env.get("VAULT_PATH", "")))

if not VAULT_PATH or not str(VAULT_PATH).strip():
    print("error: VAULT_PATH not set. run init.sh or set it in .env")
    sys.exit(1)


def get_note_path(date: datetime) -> Path:
    return VAULT_PATH / "daily-notes" / str(date.year) / date.strftime("%m") / date.strftime("%Y-%m-%d.md")


def format_entry(entry: dict) -> str:
    ts = datetime.fromisoformat(entry["ts"]).strftime("%H:%M")
    tag_str = " ".join(f"#{t}" for t in entry["tags"]) if entry["tags"] else ""
    prefix = {
        "task":       "->",
        "decision":   "->",
        "finish":     "checkmark",
        "checkpoint": "--"
    }.get(entry["type"], "-")
    line = f"- {ts} {prefix} {entry['content']}"
    if tag_str:
        line += f"  {tag_str}"
    return line


def write_pending():
    pending = get_unwritten()
    if not pending:
        print("nothing to write")
        return

    now = datetime.now()
    note_path = get_note_path(now)
    note_path.parent.mkdir(parents=True, exist_ok=True)

    if not note_path.exists():
        note_path.write_text(f"# {now.strftime('%Y-%m-%d')}\n\n## Log\n\n")

    lines = [format_entry(e) for e in pending]
    with note_path.open("a") as f:
        f.write("\n".join(lines) + "\n")

    last_ts = pending[-1]["ts"]
    mark_written(last_ts)
    print(f"wrote {len(lines)} entries to {note_path}")


if __name__ == "__main__":
    write_pending()
