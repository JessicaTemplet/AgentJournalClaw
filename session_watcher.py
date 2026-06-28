#!/usr/bin/env python3
"""
session_watcher.py

Primary approach: watches the OpenClaw session .jsonl file directly on disk,
bypassing the sessions_history API and its visibility restrictions entirely.

Usage:
    python session_watcher.py --session <path-to-session.jsonl>

    # or let it find the most recent session automatically
    python session_watcher.py --auto

Run this once at the start of your day / session. It will tail the file and
write to the state file as new exchanges arrive. The cron job handles flushing
to Obsidian independently.

To find your session file first time:
    find ~ /var/lib /opt -name "*.jsonl" 2>/dev/null | grep -i session | head -20
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import dotenv_values

_env = dotenv_values(Path(__file__).parent / ".env")

# optional: set SUMMARIZE=true in .env to run a cheap claude call to extract
# meaningful content from each exchange rather than logging raw text
SUMMARIZE = _env.get("SUMMARIZE", "false").lower() == "true"
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", _env.get("ANTHROPIC_API_KEY", ""))

# how long to wait between file checks when nothing is happening
POLL_INTERVAL = float(_env.get("POLL_INTERVAL", "1.0"))


def find_latest_session() -> Path:
    """Find the most recently modified .jsonl file under common OpenClaw paths."""
    search_roots = [
        Path.home() / ".openclaw",
        Path.home() / ".config" / "openclaw",
        Path("/var/lib/openclaw"),
        Path("/opt/openclaw"),
        Path.home() / "openclaw",
    ]
    candidates = []
    for root in search_roots:
        if root.exists():
            candidates.extend(root.rglob("*.jsonl"))

    if not candidates:
        print("error: no .jsonl session files found under common paths")
        print("run with --session <path> to specify the file directly")
        print("or find it with: find ~ /var/lib /opt -name '*.jsonl' 2>/dev/null | grep -i session")
        sys.exit(1)

    latest = max(candidates, key=lambda p: p.stat().st_mtime)
    print(f"watching: {latest}")
    return latest


def extract_content(line: dict) -> tuple[str, str] | None:
    """
    Pull meaningful content from a session jsonl line.
    Returns (event_type, content) or None if the line isn't worth logging.

    Adjust the field names here if OpenClaw uses different keys.
    Common patterns: role/content, type/text, message/text
    """
    role = line.get("role") or line.get("type") or ""
    content = line.get("content") or line.get("text") or line.get("message") or ""

    if not content or not role:
        return None

    # skip short filler
    if isinstance(content, str) and len(content.strip()) < 10:
        return None

    # flatten list content (anthropic message format)
    if isinstance(content, list):
        parts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
        content = " ".join(parts).strip()
        if not content:
            return None

    if role in ("user", "human"):
        return ("task", f"user: {content[:200]}")
    if role in ("assistant", "agent", "ai"):
        return ("task", f"agent: {content[:200]}")

    return None


def summarize_exchange(user_msg: str, agent_msg: str) -> str:
    """
    Optional: call claude-haiku to produce a one-line summary of what happened.
    Only runs if SUMMARIZE=true in .env and ANTHROPIC_API_KEY is set.
    Falls back to raw truncation if the call fails.
    """
    if not ANTHROPIC_API_KEY:
        return f"{user_msg[:100]} -> {agent_msg[:100]}"

    try:
        import urllib.request
        payload = json.dumps({
            "model": "claude-haiku-4-5-20251001",
            "max_tokens": 60,
            "messages": [{
                "role": "user",
                "content": (
                    f"Summarize this agent exchange in one short sentence (max 15 words), "
                    f"focusing on what was accomplished or decided.\n\n"
                    f"User: {user_msg[:300]}\nAgent: {agent_msg[:300]}"
                )
            }]
        }).encode()

        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages",
            data=payload,
            headers={
                "x-api-key": ANTHROPIC_API_KEY,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json"
            }
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())
            return data["content"][0]["text"].strip()
    except Exception as e:
        print(f"summarize failed, using truncation: {e}")
        return f"{user_msg[:100]} -> {agent_msg[:100]}"


def watch(session_path: Path):
    from journal_state import append_event

    print(f"[{datetime.now().strftime('%H:%M:%S')}] watching {session_path}")
    print("ctrl+c to stop\n")

    pending_user = None
    last_size = 0

    with session_path.open("r") as f:
        # seek to end so we only catch new lines from this point
        f.seek(0, 2)

        while True:
            line = f.readline()
            if not line:
                time.sleep(POLL_INTERVAL)
                continue

            line = line.strip()
            if not line:
                continue

            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue

            result = extract_content(data)
            if not result:
                continue

            event_type, content = result

            if SUMMARIZE:
                # buffer user message, summarize when we see the agent response
                role = data.get("role") or data.get("type") or ""
                if role in ("user", "human"):
                    pending_user = content
                elif role in ("assistant", "agent", "ai") and pending_user:
                    summary = summarize_exchange(pending_user, content)
                    append_event("task", summary)
                    print(f"[{datetime.now().strftime('%H:%M:%S')}] logged: {summary}")
                    pending_user = None
            else:
                append_event(event_type, content)
                print(f"[{datetime.now().strftime('%H:%M:%S')}] logged: {content[:80]}")


def main():
    parser = argparse.ArgumentParser(description="watch openclaw session file and journal to obsidian")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--session", type=Path, help="path to session .jsonl file")
    group.add_argument("--auto", action="store_true", help="find most recent session file automatically")
    args = parser.parse_args()

    if args.session:
        session_path = args.session
        if not session_path.exists():
            print(f"error: file not found: {session_path}")
            sys.exit(1)
    else:
        session_path = find_latest_session()

    try:
        watch(session_path)
    except KeyboardInterrupt:
        print("\nstopped")


if __name__ == "__main__":
    main()
