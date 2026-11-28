"""app.log configuration and privacy rules (no database required)."""
import logging

from fastapi.testclient import TestClient

from app import logging_config
from app.main import app


def capture_records():
    records = []

    class Collector(logging.Handler):
        def emit(self, record):
            records.append(record)

    handler = Collector(level=logging.DEBUG)
    logger = logging.getLogger(logging_config.LOGGER_NAME)
    logger.addHandler(handler)
    previous = logger.level
    logger.setLevel(logging.DEBUG)
    return records, lambda: (logger.removeHandler(handler), logger.setLevel(previous))


def test_request_log_omits_query_string_and_credentials():
    records, restore = capture_records()
    try:
        secret = "verify-token-that-must-not-be-logged"
        TestClient(app).get(f"/clocking/messenger/webhook?hub.verify_token={secret}",
                            headers={"Authorization": "Bearer also-secret"})
        lines = [r.getMessage() for r in records]
        assert any("path=/clocking/messenger/webhook status=403" in line for line in lines)
        assert secret not in str(lines) and "also-secret" not in str(lines)
        assert "testclient" not in str(lines)  # Client address is never logged.
    finally:
        restore()


def test_status_determines_level():
    records, restore = capture_records()
    try:
        client = TestClient(app)
        client.get("/health")
        client.get("/auth/me")
        client.get("/dashboard/styles.css")
        levels = {r.getMessage().split("path=")[1].split()[0]: r.levelno for r in records
                  if r.getMessage().startswith("request ")}
        assert levels["/health"] == logging.INFO
        assert levels["/auth/me"] == logging.WARNING
        assert levels["/dashboard/styles.css"] == logging.DEBUG
    finally:
        restore()


def test_file_logging_writes_to_configured_path(tmp_path, monkeypatch):
    target = tmp_path / "nested" / "app.log"
    monkeypatch.setenv("LOG_FILE", str(target))
    logger = logging.getLogger(logging_config.LOGGER_NAME)
    saved = (logger.handlers[:], getattr(logger, "_pigeon_configured", False))
    logger.handlers.clear()
    logger._pigeon_configured = False
    try:
        logging_config.configure_logging()
        logging_config.configure_logging()  # Idempotent: no duplicate handlers.
        assert len(logger.handlers) == 2
        logger.info("written to file")
        for handler in logger.handlers:
            handler.flush()
        assert "written to file" in target.read_text(encoding="utf-8")
    finally:
        for handler in logger.handlers:
            handler.close()
        logger.handlers[:] = saved[0]
        logger._pigeon_configured = saved[1]


def test_request_line_format():
    assert logging_config.request_line("GET", "/health", 200, 1.234) == \
        "request method=GET path=/health status=200 duration_ms=1.2"
