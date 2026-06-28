#!/usr/bin/env python3
"""
proxy_harness.py

Backup approach: a lightweight HTTP proxy that sits between the Telegram
frontend and the OpenClaw agent. Every request and response passes through it.
Captures exchanges automatically with zero agent cooperation.

Usage:
    python proxy_harness.py

Then point your Telegram bot / OpenClaw frontend at:
    http://localhost:<PROXY_PORT>

instead of directly at OpenClaw. Set OPENCLAW_URL in .env to your actual
OpenClaw endpoint.

.env keys used:
    OPENCLAW_URL=http://localhost:8080   # where openclaw actually listens
    PROXY_PORT=8081                      # port this proxy listens on
    SUMMARIZE=false                      # set true to summarize via claude haiku
    ANTHROPIC_API_KEY=sk-...            # only needed if SUMMARIZE=true
"""

import json
import os
import sys
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlparse
import urllib.request
import urllib.error

from dotenv import dotenv_values

_env = dotenv_values(Path(__file__).parent / ".env")

OPENCLAW_URL = os.environ.get("OPENCLAW_URL", _env.get("OPENCLAW_URL", "http://localhost:8080")).rstrip("/")
PROXY_PORT = int(os.environ.get("PROXY_PORT", _env.get("PROXY_PORT", "8081")))
SUMMARIZE = _env.get("SUMMARIZE", "false").lower() == "true"
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", _env.get("ANTHROPIC_API_KEY", ""))

if not OPENCLAW_URL or OPENCLAW_URL == "http://localhost:8080":
    # not a hard error, but warn
    print("warning: OPENCLAW_URL not set in .env, defaulting to http://localhost:8080")


def extract_user_message(body: dict) -> str | None:
    """Pull the user message out of the request body. Adjust for OpenClaw's schema."""
    # try common patterns
    msg = (
        body.get("message")
        or body.get("text")
        or body.get("content")
        or body.get("input")
    )
    if isinstance(msg, list):
        parts = [b.get("text", "") for b in msg if isinstance(b, dict)]
        msg = " ".join(parts).strip()
    return str(msg)[:300] if msg else None


def extract_agent_response(body: dict) -> str | None:
    """Pull the agent response out of the response body. Adjust for OpenClaw's schema."""
    # anthropic message format
    content = body.get("content")
    if isinstance(content, list):
        parts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
        return " ".join(parts).strip()[:300] or None

    # flat formats
    return (
        body.get("response")
        or body.get("text")
        or body.get("message")
        or (str(content)[:300] if content else None)
    )


def summarize_exchange(user_msg: str, agent_msg: str) -> str:
    if not ANTHROPIC_API_KEY:
        return f"{user_msg[:100]} -> {agent_msg[:100]}"
    try:
        payload = json.dumps({
            "model": "claude-haiku-4-5-20251001",
            "max_tokens": 60,
            "messages": [{
                "role": "user",
                "content": (
                    f"Summarize this agent exchange in one short sentence (max 15 words), "
                    f"focusing on what was accomplished or decided.\n\n"
                    f"User: {user_msg}\nAgent: {agent_msg}"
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
        print(f"summarize failed: {e}")
        return f"{user_msg[:100]} -> {agent_msg[:100]}"


def log_exchange(user_msg: str | None, agent_msg: str | None):
    """Write the exchange to the state file."""
    from journal_state import append_event

    if not user_msg and not agent_msg:
        return

    if SUMMARIZE and user_msg and agent_msg:
        summary = summarize_exchange(user_msg, agent_msg)
        append_event("task", summary)
        print(f"[{datetime.now().strftime('%H:%M:%S')}] logged (summarized): {summary}")
    else:
        if user_msg:
            append_event("task", f"user: {user_msg[:200]}")
        if agent_msg:
            append_event("task", f"agent: {agent_msg[:200]}")
        print(f"[{datetime.now().strftime('%H:%M:%S')}] logged exchange")


class ProxyHandler(BaseHTTPRequestHandler):

    def log_message(self, format, *args):
        # suppress default access log, we do our own
        pass

    def do_POST(self):
        self._proxy("POST")

    def do_GET(self):
        self._proxy("GET")

    def do_PUT(self):
        self._proxy("PUT")

    def do_DELETE(self):
        self._proxy("DELETE")

    def _proxy(self, method: str):
        # read request body
        length = int(self.headers.get("Content-Length", 0))
        raw_body = self.rfile.read(length) if length else b""

        # try to parse as json to extract user message
        user_msg = None
        try:
            req_json = json.loads(raw_body)
            user_msg = extract_user_message(req_json)
        except (json.JSONDecodeError, Exception):
            pass

        # forward to openclaw
        target_url = f"{OPENCLAW_URL}{self.path}"
        forward_headers = {
            k: v for k, v in self.headers.items()
            if k.lower() not in ("host", "content-length")
        }

        try:
            req = urllib.request.Request(
                target_url,
                data=raw_body if raw_body else None,
                headers=forward_headers,
                method=method
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                resp_status = resp.status
                resp_headers = dict(resp.headers)
                resp_body = resp.read()
        except urllib.error.HTTPError as e:
            resp_status = e.code
            resp_headers = dict(e.headers)
            resp_body = e.read()
        except Exception as e:
            print(f"proxy error forwarding to openclaw: {e}")
            self.send_error(502, f"upstream error: {e}")
            return

        # send response back to client
        self.send_response(resp_status)
        skip_headers = {"transfer-encoding", "content-encoding", "content-length"}
        for k, v in resp_headers.items():
            if k.lower() not in skip_headers:
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(resp_body)))
        self.end_headers()
        self.wfile.write(resp_body)

        # extract agent message and log the exchange
        agent_msg = None
        try:
            resp_json = json.loads(resp_body)
            agent_msg = extract_agent_response(resp_json)
        except (json.JSONDecodeError, Exception):
            pass

        if user_msg or agent_msg:
            threading.Thread(
                target=log_exchange,
                args=(user_msg, agent_msg),
                daemon=True
            ).start()


def main():
    if not OPENCLAW_URL:
        print("error: OPENCLAW_URL not set in .env")
        sys.exit(1)

    print(f"proxy harness starting")
    print(f"  listening on:  http://localhost:{PROXY_PORT}")
    print(f"  forwarding to: {OPENCLAW_URL}")
    print(f"  summarize:     {SUMMARIZE}")
    print(f"  ctrl+c to stop\n")

    server = HTTPServer(("localhost", PROXY_PORT), ProxyHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")


if __name__ == "__main__":
    main()
