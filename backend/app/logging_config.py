"""Operational logging to stdout and a rotating app.log file.

Privacy rules (consistent with rate_limits.py, which never stores raw IPs):
never log query strings (webhook verify tokens travel there), headers, request
or response bodies, bearer/device/QR tokens, passwords or client IP addresses.
Business history belongs in the audit_logs table, not here.
"""
import logging
import os
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOGGER_NAME = "pigeon"
DEFAULT_LOG_FILE = Path(__file__).resolve().parents[1] / "logs" / "app.log"
MAX_BYTES = 5 * 1024 * 1024
BACKUP_COUNT = 5
_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"

logger = logging.getLogger(LOGGER_NAME)


def configure_logging() -> logging.Logger:
    """Idempotent: safe to call again on reload or in tests.

    LOG_FILE sets the file path; an empty LOG_FILE disables file output.
    LOG_LEVEL accepts standard names (default INFO).
    """
    if getattr(logger, "_pigeon_configured", False):
        return logger
    level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    level = logging.getLevelName(level_name)
    if not isinstance(level, int):
        level = logging.INFO
    logger.setLevel(level)
    logger.propagate = False
    formatter = logging.Formatter(_FORMAT, datefmt="%Y-%m-%dT%H:%M:%SZ")
    formatter.converter = time.gmtime  # UTC timestamps, matching the database.

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    logger.addHandler(console)

    log_file = os.getenv("LOG_FILE", str(DEFAULT_LOG_FILE))
    if log_file:
        path = Path(log_file)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            file_handler = RotatingFileHandler(path, maxBytes=MAX_BYTES,
                                               backupCount=BACKUP_COUNT, encoding="utf-8")
            file_handler.setFormatter(formatter)
            logger.addHandler(file_handler)
        except OSError as exc:
            # A read-only filesystem must not stop the API; stdout still works.
            logger.warning("File logging disabled: %s", exc.strerror or type(exc).__name__)
    logger._pigeon_configured = True
    return logger


def request_line(method: str, path: str, status: int, duration_ms: float) -> str:
    """One request summary. Path only: the query string is deliberately excluded."""
    return f"request method={method} path={path} status={status} duration_ms={duration_ms:.1f}"
