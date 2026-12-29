from __future__ import annotations

import logging
from pathlib import Path

from rich.logging import RichHandler

from akq.config import get_settings


def setup_logging() -> None:
    s = get_settings()
    level = getattr(logging, s.log_level.upper(), logging.INFO)

    Path("logs").mkdir(parents=True, exist_ok=True)

    fmt = "%(asctime)s %(levelname)s %(name)s - %(message)s"
    logging.basicConfig(
        level=level,
        format=fmt,
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[
            RichHandler(rich_tracebacks=True, markup=True),
            logging.FileHandler("logs/app.log", encoding="utf-8"),
        ],
    )

