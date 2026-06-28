"""
Thin wrapper your agent calls during normal turns.
No session access needed, no context injection, no cost.
"""
from journal_state import append_event


def log_task(description: str, project: str = None):
    tags = [project] if project else []
    append_event("task", description, tags)


def log_decision(description: str, project: str = None):
    tags = [project] if project else []
    append_event("decision", description, tags)


def log_finish(description: str, project: str = None):
    tags = [project] if project else []
    append_event("finish", description, tags)


def checkpoint(note: str = "session checkpoint"):
    """Call this at natural breakpoints or session end."""
    append_event("checkpoint", note)
