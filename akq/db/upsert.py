from __future__ import annotations

import json
from typing import Iterable, Optional

import pandas as pd
from sqlalchemy import Table, text
from sqlalchemy.engine import Connection, Engine


def _cols(table: Table) -> list[str]:
    return [c.name for c in table.columns]


def upsert_df(
    engine: Engine,
    table: Table,
    df: pd.DataFrame,
    update_cols: Optional[Iterable[str]] = None,
    chunksize: int = 2000,
) -> int:
    """
    MySQL 批量 upsert：INSERT ... ON DUPLICATE KEY UPDATE ...
    要求 table 已有主键/唯一键。
    """
    if df.empty:
        return 0

    cols = _cols(table)
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise ValueError(f"missing columns for {table.name}: {missing}")

    use_df = df[cols].copy()
    use_df = use_df.where(pd.notna(use_df), None)

    if update_cols is None:
        pk = {c.name for c in table.primary_key.columns}
        update_cols = [c for c in cols if c not in pk]
    update_cols = list(update_cols)

    insert_cols_sql = ", ".join(f"`{c}`" for c in cols)
    values_sql = ", ".join(f":{c}" for c in cols)
    update_sql = ", ".join(f"`{c}`=VALUES(`{c}`)" for c in update_cols)
    stmt = text(
        f"INSERT INTO `{table.name}` ({insert_cols_sql}) "
        f"VALUES ({values_sql}) "
        f"ON DUPLICATE KEY UPDATE {update_sql}"
    )

    total = 0
    records = use_df.to_dict(orient="records")
    clean_records = []
    for rec in records:
        clean = {}
        for k, v in rec.items():
            if v is None or (isinstance(v, float) and pd.isna(v)):
                clean[k] = None
            elif isinstance(v, (dict, list)):
                clean[k] = json.dumps(v, ensure_ascii=False, default=str)
            else:
                clean[k] = v
        clean_records.append(clean)
    with engine.begin() as conn:  # type: Connection
        for i in range(0, len(clean_records), chunksize):
            batch = clean_records[i : i + chunksize]
            conn.execute(stmt, batch)
            total += len(batch)
    return total

