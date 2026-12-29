from __future__ import annotations

from typing import Any, Mapping, Optional

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine


def read_sql(
    sql: str,
    engine: Engine,
    params: Optional[Mapping[str, Any]] = None,
) -> pd.DataFrame:
    """执行参数化 SQL 并返回 DataFrame（SQLAlchemy 2.x 需 text() 绑定参数）。"""
    return pd.read_sql(text(sql), engine, params=dict(params or {}))
