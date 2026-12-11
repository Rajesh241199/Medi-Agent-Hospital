import json
import logging

from datetime import datetime, timezone
from pathlib import Path
from logging.handlers import RotatingFileHandler


class JSONFormatter(logging.Formatter):

    def format(self, record: logging.LogRecord) -> str:

        payload = {
            "timestamp": datetime.fromtimestamp(
                record.created,
                tz=timezone.utc,
            ).isoformat(),

            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }

        if record.exc_info:
            payload["exception_type"] = (
                record.exc_info[0].__name__
            )

        return json.dumps(
            payload,
            ensure_ascii=False,
        )


def configure_logging(
    log_level: str,
    log_directory: Path,
) -> None:

    log_directory.mkdir(
        parents=True,
        exist_ok=True,
    )

    formatter = JSONFormatter()

    console_handler = logging.StreamHandler()

    console_handler.setFormatter(formatter)

    file_handler = RotatingFileHandler(
        filename=log_directory / "mediagent.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )

    file_handler.setFormatter(formatter)

    logger = logging.getLogger("app")

    logger.setLevel(log_level)

    for handler in logger.handlers[:]:

        logger.removeHandler(handler)

        handler.close()

    logger.addHandler(console_handler)

    logger.addHandler(file_handler)

    logger.propagate = False


def get_logger(name: str) -> logging.Logger:

    return logging.getLogger(name)