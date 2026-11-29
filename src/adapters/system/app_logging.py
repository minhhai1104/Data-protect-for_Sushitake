"""Application-wide rotating file logging with secret sanitization and crash hooks.

Ensures `--windowed` PyInstaller executables never lose unhandled exception
tracebacks while redacting sensitive credentials (bot_token, X-Relay-Secret,
secret=, DP-PAIR) from `%APPDATA%\\DataProtect\\app_diag.log`.
"""

from __future__ import annotations

import contextlib
import importlib
import logging
import os
import re
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

_DEFAULT_MAX_BYTES = 2 * 1024 * 1024
_DEFAULT_BACKUP_COUNT = 2
_LOG_FILENAME = "app_diag.log"

_TELEGRAM_URL_RE = re.compile(r"(https?://api\.telegram\.org/bot)[^/\s\"'<>]+", re.IGNORECASE)
_TELEGRAM_TOKEN_RE = re.compile(r"\b\d{6,15}:[A-Za-z0-9_-]{20,}\b")
_KV_SECRET_RE = re.compile(
    r"((?:x-relay-secret|relay_secret|bot_token|secret_token|secret|password)"
    r"""["']?\s*[:=]\s*["']?)([^"'\s,}&;]+)""",
    re.IGNORECASE,
)
_PAIRING_CODE_RE = re.compile(r"DP-PAIR:[A-Za-z0-9_=-]+")

_original_sys_excepthook = sys.excepthook
_original_threading_excepthook = threading.excepthook


def get_default_app_data_dir() -> Path:
    """Resolve `%APPDATA%\\DataProtect`, delegating to `app_paths` if available."""
    try:
        mod = importlib.import_module("src.adapters.security.app_paths")
        fn = getattr(mod, "get_app_data_dir", None)
        if callable(fn):
            resolved = Path(fn())
            resolved.mkdir(parents=True, exist_ok=True)
            return resolved
    except ImportError:
        pass

    app_data = os.environ.get("APPDATA")
    base = Path(app_data) if app_data else (Path.home() / ".config")
    target = base / "DataProtect"
    target.mkdir(parents=True, exist_ok=True)
    return target


def sanitize_sensitive_text(text: str) -> str:
    """Mask Telegram bot tokens, relay secrets, and pairing payloads from text."""
    if not text:
        return text
    masked = _TELEGRAM_URL_RE.sub(r"\1***REDACTED***", text)
    masked = _TELEGRAM_TOKEN_RE.sub("***REDACTED_TOKEN***", masked)
    masked = _KV_SECRET_RE.sub(r"\1***REDACTED***", masked)
    masked = _PAIRING_CODE_RE.sub("DP-PAIR:***REDACTED***", masked)
    return masked


class SecretSanitizerFilter(logging.Filter):
    """Logging filter that redacts sensitive secrets from log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except Exception:
            rendered = str(record.msg)

        sanitized = sanitize_sensitive_text(rendered)
        if sanitized != rendered:
            record.msg = sanitized
            record.args = None

        if record.exc_text:
            record.exc_text = sanitize_sensitive_text(record.exc_text)
        return True


def _flush_root_handlers() -> None:
    root = logging.getLogger()
    for handler in list(root.handlers):
        with contextlib.suppress(Exception):
            handler.flush()


def _install_crash_hooks() -> None:
    """Install sys and threading excepthooks to persist fatal tracebacks."""
    crash_logger = logging.getLogger("dataprotect.crash")

    if not getattr(sys.excepthook, "_dataprotect_hook", False):
        def _sys_hook(exc_type: type[BaseException], exc_value: BaseException, exc_tb: Any) -> None:
            if issubclass(exc_type, KeyboardInterrupt):
                _original_sys_excepthook(exc_type, exc_value, exc_tb)
                return
            crash_logger.critical(
                "Uncaught exception on main thread",
                exc_info=(exc_type, exc_value, exc_tb),
            )
            _flush_root_handlers()
            if _original_sys_excepthook is not sys.__excepthook__:
                with contextlib.suppress(Exception):
                    _original_sys_excepthook(exc_type, exc_value, exc_tb)

        _sys_hook._dataprotect_hook = True  # type: ignore[attr-defined]
        sys.excepthook = _sys_hook

    if not getattr(threading.excepthook, "_dataprotect_hook", False):
        def _thread_hook(args: threading.ExceptHookArgs) -> None:
            if args.exc_type is SystemExit:
                return
            thread_name = args.thread.name if args.thread else "unknown"
            if args.exc_value is not None:
                crash_logger.critical(
                    "Uncaught exception in background thread '%s'",
                    thread_name,
                    exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
                )
            else:
                crash_logger.critical(
                    "Uncaught exception in background thread '%s': %s",
                    thread_name,
                    args.exc_type,
                )
            _flush_root_handlers()
            if _original_threading_excepthook is not threading.__excepthook__:
                with contextlib.suppress(Exception):
                    _original_threading_excepthook(args)

        _thread_hook._dataprotect_hook = True  # type: ignore[attr-defined]
        threading.excepthook = _thread_hook


def setup_app_logging(log_dir: Path | None = None, level: int = logging.INFO) -> Path:
    """Configure root rotating diagnostic logger with secret filtering and crash hooks."""
    target_dir = Path(log_dir) if log_dir is not None else get_default_app_data_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    log_path = (target_dir / _LOG_FILENAME).resolve()

    root = logging.getLogger()

    # Reuse matching handler or replace previous app_diag handler pointing elsewhere
    for existing in list(root.handlers):
        if getattr(existing, "_dataprotect_diag_handler", False):
            existing_path = Path(getattr(existing, "baseFilename", "")).resolve()
            if existing_path == log_path:
                _install_crash_hooks()
                return log_path
            root.removeHandler(existing)
            with contextlib.suppress(Exception):
                existing.close()

    handler = RotatingFileHandler(
        str(log_path),
        maxBytes=_DEFAULT_MAX_BYTES,
        backupCount=_DEFAULT_BACKUP_COUNT,
        encoding="utf-8",
    )
    handler.setLevel(level)
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
    handler.addFilter(SecretSanitizerFilter())
    handler._dataprotect_diag_handler = True  # type: ignore[attr-defined]

    root.addHandler(handler)
    if root.level == logging.NOTSET or root.level > level:
        root.setLevel(level)

    _install_crash_hooks()
    return log_path
