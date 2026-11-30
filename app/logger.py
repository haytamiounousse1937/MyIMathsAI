"""Logging with automatic secret redaction.

Any value registered with register_secret() is replaced by dots in every log line,
both in the log file and in the GUI.
"""
from __future__ import annotations

import logging
import queue
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.config import ROOT
LOG_DIR = ROOT / "logs"
_secrets: set[str] = set()


def register_secret(value: str | None) -> None:
    if value and len(value) >= 3:
        _secrets.add(value)


def clear_secrets() -> None:
    _secrets.clear()


class RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        for s in _secrets:
            if s in msg:
                msg = msg.replace(s, "••••")
        record.msg = msg
        record.args = ()
        return True


class QueueHandler(logging.Handler):
    """Sends log lines to the GUI through a thread-safe queue."""

    def __init__(self, q: queue.Queue):
        super().__init__()
        self.q = q

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.q.put(("log", record.levelname, self.format(record)))
        except Exception:
            pass


def setup_logging(gui_queue: queue.Queue | None = None) -> logging.Logger:
    logger = logging.getLogger("myimaths")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    LOG_DIR.mkdir(exist_ok=True)

    file_h = RotatingFileHandler(LOG_DIR / "app.log", maxBytes=500_000, backupCount=2, encoding="utf-8")
    file_h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    file_h.addFilter(RedactFilter())
    logger.addHandler(file_h)

    if gui_queue is not None:
        gh = QueueHandler(gui_queue)
        gh.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S"))
        gh.addFilter(RedactFilter())
        logger.addHandler(gh)
    else:
        sh = logging.StreamHandler()
        sh.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
        sh.addFilter(RedactFilter())
        logger.addHandler(sh)
    return logger
