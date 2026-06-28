import json
import os
from datetime import datetime
from pathlib import Path
from filelock import FileLock

STATE_FILE = Path.home() / ".journal_state.json"
LOCK_FILE = STATE_FILE.with_suffix(".lock")


def append_event(event_type: str, content: str, tags: list[str] = None):
    """Call this from the main session whenever something notable happens."""
    lock = FileLock(LOCK_FILE)
    with lock:
        state = _load()
        entry = {
            "ts": datetime.now().isoformat(),
            "type": event_type,  # "task", "decision", "finish", "checkpoint"
            "content": content,
            "tags": tags or [],
            "written": False
        }
        state["pending"].append(entry)
        state["last_activity"] = entry["ts"]
        _save(state)


def mark_written(up_to_ts: str):
    """Mark all entries up to this timestamp as written to Obsidian."""
    lock = FileLock(LOCK_FILE)
    with lock:
        state = _load()
        for entry in state["pending"]:
            if entry["ts"] <= up_to_ts:
                entry["written"] = True
        state["pending"] = [e for e in state["pending"] if not e["written"]]
        _save(state)


def get_unwritten() -> list[dict]:
    lock = FileLock(LOCK_FILE)
    with lock:
        return [e for e in _load()["pending"] if not e["written"]]


def _load() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"pending": [], "last_activity": None}


def _save(state: dict):
    STATE_FILE.write_text(json.dumps(state, indent=2))
