"""Logging configuration."""

from __future__ import annotations

import logging as std_logging
from logging.handlers import TimedRotatingFileHandler
from typing import cast

import structlog
from rich.console import Console
from rich.logging import RichHandler
from structlog.stdlib import ProcessorFormatter
from structlog.typing import Processor

from nostr_dev.config import load_config


def _log_level(verbose: bool, debug: bool) -> int:
    if debug:
        return std_logging.DEBUG
    if verbose:
        return std_logging.INFO
    return std_logging.WARNING


def setup_logging(verbose: bool, debug: bool) -> None:
    """Configure JSON file logging and human-friendly terminal logging."""
    config = load_config()
    config.log_dir.mkdir(parents=True, exist_ok=True)
    log_file = config.log_dir / "nostr-dev.log"
    level = _log_level(verbose, debug)

    shared_processors: list[Processor] = [
        cast(Processor, structlog.contextvars.merge_contextvars),
        cast(Processor, structlog.stdlib.add_logger_name),
        cast(Processor, structlog.stdlib.add_log_level),
        cast(Processor, structlog.processors.TimeStamper(fmt="iso", utc=True)),
    ]

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    file_handler = TimedRotatingFileHandler(
        log_file,
        when="midnight",
        backupCount=14,
        encoding="utf-8",
    )
    file_handler.setLevel(std_logging.DEBUG)
    file_handler.setFormatter(
        ProcessorFormatter(
            processor=structlog.processors.JSONRenderer(),
            foreign_pre_chain=shared_processors,
        )
    )

    console_handler = RichHandler(
        console=Console(stderr=True),
        rich_tracebacks=True,
        markup=False,
        show_time=False,
        show_path=debug,
    )
    console_handler.setLevel(level)
    console_handler.setFormatter(
        ProcessorFormatter(
            processor=structlog.dev.ConsoleRenderer(colors=False),
            foreign_pre_chain=shared_processors,
        )
    )

    root_logger = std_logging.getLogger()
    root_logger.handlers.clear()
    root_logger.setLevel(std_logging.DEBUG)
    root_logger.addHandler(file_handler)
    root_logger.addHandler(console_handler)
