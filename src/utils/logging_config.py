"""
Structured logging configuration with rotating file handler and console output.
"""

import logging
import os
from logging.handlers import RotatingFileHandler
from typing import Optional


def configure_logging(
    log_level: Optional[str] = None,
    log_file: Optional[str] = None,
    max_bytes: int = 5 * 1024 * 1024,
    backup_count: int = 3,
) -> logging.Logger:
    """
    Configure root logger with console stream and optional rotating file handler.
    Safe to call multiple times without duplicating handlers.
    """
    level_name = (log_level or os.environ.get("LOG_LEVEL", "INFO")).upper()
    level = getattr(logging, level_name, logging.INFO)

    root = logging.getLogger()
    root.setLevel(level)

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    if not any(isinstance(h, logging.StreamHandler) and not isinstance(h, RotatingFileHandler) for h in root.handlers):
        stream_handler = logging.StreamHandler()
        stream_handler.setLevel(level)
        stream_handler.setFormatter(fmt)
        root.addHandler(stream_handler)

    target_file = log_file or os.environ.get("SAFEGUARD_LOG_FILE", "logs/safeguard.log")
    if target_file:
        abs_target = os.path.abspath(target_file)
        if not any(
            isinstance(h, RotatingFileHandler) and getattr(h, "baseFilename", None) == abs_target
            for h in root.handlers
        ):
            try:
                os.makedirs(os.path.dirname(abs_target), exist_ok=True)
                file_handler = RotatingFileHandler(
                    abs_target,
                    maxBytes=max_bytes,
                    backupCount=backup_count,
                    encoding="utf-8",
                )
                file_handler.setLevel(level)
                file_handler.setFormatter(fmt)
                root.addHandler(file_handler)
            except OSError as exc:
                root.warning("Could not initialize log file %s: %s", target_file, exc)

    return root
