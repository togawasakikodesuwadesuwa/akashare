from akq.db.engine import get_engine
from akq.db.read_sql import read_sql

e = get_engine()
q1 = read_sql(
    "SELECT MIN(trade_date) mn, MAX(trade_date) mx, "
    "COUNT(DISTINCT trade_date) days, COUNT(*) row_cnt FROM fact_price_daily",
    e,
)
q2 = read_sql(
    "SELECT MIN(trade_date) mn, MAX(trade_date) mx, COUNT(*) row_cnt "
    "FROM fact_index_daily WHERE index_code='sh000300'",
    e,
)
q3 = read_sql("SELECT COUNT(*) row_cnt FROM fact_market_timing", e)
print("price:", q1.to_dict("records"))
print("index:", q2.to_dict("records"))
print("timing:", q3.to_dict("records"))
