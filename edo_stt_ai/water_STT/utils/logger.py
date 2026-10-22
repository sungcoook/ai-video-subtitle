"""
utils/logger.py
===============
전체 프로젝트 공용 로거.
Windows cp949 인코딩 문제는 PYTHONIOENCODING 환경변수로 해결 (manager.py에서 설정).
"""

from __future__ import annotations

import logging
import sys
from datetime import datetime
from pathlib import Path


_loggers: dict[str, logging.Logger] = {}
_file_handler: logging.FileHandler | None = None


def _get_level(debug_mode: int) -> int:
    if debug_mode >= 2:   return logging.DEBUG
    elif debug_mode >= 1: return logging.INFO
    else:                 return logging.WARNING


def _init_file_handler(log_dir: str, debug_mode: int) -> logging.FileHandler:
    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file  = log_path / f"run_{timestamp}.log"

    handler = logging.FileHandler(log_file, encoding="utf-8")
    handler.setLevel(_get_level(debug_mode))
    handler.setFormatter(logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    ))

    for old in sorted(log_path.glob("run_*.log"))[:-10]:
        try: old.unlink()
        except OSError: pass

    return handler


def get_logger(name: str) -> logging.Logger:
    global _file_handler

    if name in _loggers:
        return _loggers[name]

    try:
        from config.settings import settings
        log_dir    = settings.log_dir
        debug_mode = settings.debug_mode
    except Exception:
        log_dir    = "./logs"
        debug_mode = 1

    level = _get_level(debug_mode)

    if _file_handler is None:
        _file_handler = _init_file_handler(log_dir, debug_mode)

    logger = logging.getLogger(name)
    logger.setLevel(level)
    logger.propagate = False

    if not logger.handlers:
        console = logging.StreamHandler(sys.stdout)
        console.setLevel(level)
        console.setFormatter(logging.Formatter("[%(levelname)s] %(name)s - %(message)s"))
        logger.addHandler(console)
        logger.addHandler(_file_handler)

    _loggers[name] = logger
    return logger
