"""Shared logging setup for application agents."""

from __future__ import annotations

import logging
from pathlib import Path


AGENT_LOG_PATH = Path(__file__).parent.parent / "logs" / "agent_log.txt"


def get_agent_logger(agent_name: str) -> logging.Logger:
    """Return an INFO logger that writes agent-prefixed entries to the shared log."""
    if not agent_name.strip():
        raise ValueError("agent_name must not be empty")

    log_path = AGENT_LOG_PATH.resolve()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(agent_name)
    if not any(
        getattr(handler, "baseFilename", None) == str(log_path)
        for handler in logger.handlers
    ):
        handler = logging.FileHandler(log_path, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s [%(name)s] %(message)s"))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    return logger
