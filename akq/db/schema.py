from __future__ import annotations

from sqlalchemy import (
    BIGINT,
    DATE,
    DECIMAL,
    INTEGER,
    JSON,
    VARCHAR,
    Column,
    Index,
    MetaData,
    Table,
    Text,
    text,
)

from akq.db.engine import get_engine

metadata = MetaData()


dim_calendar = Table(
    "dim_calendar",
    metadata,
    Column("trade_date", DATE, primary_key=True),
    Column("is_open", INTEGER, nullable=False),
    Column("source", VARCHAR(32), nullable=False, server_default=text("'tushare'")),
)


dim_symbol = Table(
    "dim_symbol",
    metadata,
    Column("symbol", VARCHAR(16), primary_key=True),
    Column("name", VARCHAR(64), nullable=False),
    Column("exchange", VARCHAR(8), nullable=True),
    Column("raw", JSON, nullable=True),
)


fact_price_daily = Table(
    "fact_price_daily",
    metadata,
    Column("symbol", VARCHAR(16), primary_key=True),
    Column("trade_date", DATE, primary_key=True),
    Column("open", DECIMAL(18, 6), nullable=True),
    Column("high", DECIMAL(18, 6), nullable=True),
    Column("low", DECIMAL(18, 6), nullable=True),
    Column("close", DECIMAL(18, 6), nullable=True),
    Column("volume", BIGINT, nullable=True),
    Column("amount", DECIMAL(20, 2), nullable=True),
    Column("adj_factor", DECIMAL(18, 8), nullable=True),
    Column("source", VARCHAR(32), nullable=False, server_default=text("'tushare'")),
)

Index("idx_fact_price_daily_date", fact_price_daily.c.trade_date)


fact_index_daily = Table(
    "fact_index_daily",
    metadata,
    Column("index_code", VARCHAR(16), primary_key=True),
    Column("trade_date", DATE, primary_key=True),
    Column("open", DECIMAL(18, 6), nullable=True),
    Column("high", DECIMAL(18, 6), nullable=True),
    Column("low", DECIMAL(18, 6), nullable=True),
    Column("close", DECIMAL(18, 6), nullable=True),
    Column("volume", BIGINT, nullable=True),
    Column("amount", DECIMAL(20, 2), nullable=True),
    Column("source", VARCHAR(32), nullable=False, server_default=text("'tushare'")),
)

Index("idx_fact_index_daily_date", fact_index_daily.c.trade_date)


fact_market_timing = Table(
    "fact_market_timing",
    metadata,
    Column("trade_date", DATE, primary_key=True),
    Column("ebs_spread", DECIMAL(18, 8), nullable=True),
    Column("congestion", DECIMAL(18, 8), nullable=True),
    Column("northbound_net", DECIMAL(20, 2), nullable=True),
    Column("source", VARCHAR(32), nullable=False, server_default=text("'tushare'")),
)

Index("idx_fact_market_timing_date", fact_market_timing.c.trade_date)


fact_status = Table(
    "fact_status",
    metadata,
    Column("symbol", VARCHAR(16), primary_key=True),
    Column("trade_date", DATE, primary_key=True),
    Column("is_suspended", INTEGER, nullable=False),
    Column("is_st", INTEGER, nullable=False),
    Column("flags", Text, nullable=True),
)

Index("idx_fact_status_date", fact_status.c.trade_date)


feat_factors = Table(
    "feat_factors",
    metadata,
    Column("symbol", VARCHAR(16), primary_key=True),
    Column("trade_date", DATE, primary_key=True),
    Column("mom_20", DECIMAL(18, 8), nullable=True),
    Column("mom_60", DECIMAL(18, 8), nullable=True),
    Column("mom_120", DECIMAL(18, 8), nullable=True),
    Column("rev_5", DECIMAL(18, 8), nullable=True),
    Column("vol_20", DECIMAL(18, 8), nullable=True),
    Column("liq_amount_20", DECIMAL(20, 2), nullable=True),
    Column("raw", JSON, nullable=True),
)

Index("idx_feat_factors_date", feat_factors.c.trade_date)


sig_targets = Table(
    "sig_targets",
    metadata,
    Column("strategy_id", VARCHAR(16), primary_key=True),
    Column("trade_date", DATE, primary_key=True),
    Column("symbol", VARCHAR(16), primary_key=True),
    Column("score", DECIMAL(18, 8), nullable=False),
    Column("target_weight", DECIMAL(18, 8), nullable=False),
    Column("reason", Text, nullable=True),
    Column("meta", JSON, nullable=True),
)

Index("idx_sig_targets_date", sig_targets.c.trade_date)
Index("idx_sig_targets_symbol", sig_targets.c.symbol)


bt_trades = Table(
    "bt_trades",
    metadata,
    Column("bt_id", VARCHAR(64), primary_key=True),
    Column("trade_date", DATE, primary_key=True),
    Column("symbol", VARCHAR(16), primary_key=True),
    Column("qty", BIGINT, nullable=False),
    Column("price", DECIMAL(18, 6), nullable=False),
    Column("fee", DECIMAL(18, 6), nullable=False),
    Column("side", VARCHAR(8), nullable=False),
    Column("raw", JSON, nullable=True),
)

Index("idx_bt_trades_date", bt_trades.c.trade_date)


bt_nav = Table(
    "bt_nav",
    metadata,
    Column("bt_id", VARCHAR(64), primary_key=True),
    Column("trade_date", DATE, primary_key=True),
    Column("nav", DECIMAL(18, 8), nullable=False),
    Column("drawdown", DECIMAL(18, 8), nullable=False),
    Column("exposure", DECIMAL(18, 8), nullable=False),
    Column("raw", JSON, nullable=True),
)

Index("idx_bt_nav_date", bt_nav.c.trade_date)


def create_all() -> None:
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text("SET sql_mode='STRICT_ALL_TABLES'"))
    metadata.create_all(engine)
    migrate_schema(engine)


def migrate_schema(engine=None) -> None:
    """增量迁移：为已有库补充 strategy_id 等字段。"""
    if engine is None:
        engine = get_engine()
    with engine.begin() as conn:
        table_exists = conn.execute(
            text(
                "SELECT COUNT(*) FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'sig_targets'"
            )
        ).scalar()
        if not table_exists:
            return
        rows = conn.execute(
            text(
                "SELECT COUNT(*) FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'sig_targets' "
                "AND COLUMN_NAME = 'strategy_id'"
            )
        ).scalar()
        if rows == 0:
            conn.execute(text("ALTER TABLE sig_targets DROP PRIMARY KEY"))
            conn.execute(
                text(
                    "ALTER TABLE sig_targets "
                    "ADD COLUMN strategy_id VARCHAR(16) NOT NULL DEFAULT 'v1' FIRST, "
                    "ADD PRIMARY KEY (strategy_id, trade_date, symbol)"
                )
            )

