"""로깅 유틸리티."""

import logging
from pathlib import Path
from typing import Optional


def get_logger(name: str, log_file: Optional[str | Path] = None) -> logging.Logger:
    """표준 로거를 생성한다."""
    logger = logging.getLogger(name)
    logger.setLevel(logging.DEBUG)
    logger.propagate = False

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    if log_file is not None:
        log_file = Path(log_file)
        log_file.parent.mkdir(parents=True, exist_ok=True)
        resolved_path = str(log_file.resolve())
        if not any(isinstance(h, logging.FileHandler) and str(Path(h.baseFilename).resolve()) == resolved_path for h in logger.handlers):
            file_handler = logging.FileHandler(log_file, encoding="utf-8")
            file_handler.setFormatter(formatter)
            logger.addHandler(file_handler)

    if not any(type(h) is logging.StreamHandler for h in logger.handlers):
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(formatter)
        logger.addHandler(stream_handler)

    return logger
