from dotenv import load_dotenv

load_dotenv()

from akq.db.engine import get_engine
from akq.db.read_sql import read_sql

e = get_engine()
hs = read_sql(
    """
    SELECT trade_date, close FROM fact_index_daily
    WHERE index_code = 'sh000300' AND trade_date >= '2015-01-01'
    ORDER BY trade_date
    """,
    e,
)
hs["close"] = hs["close"].astype(float)
hs["year"] = hs["trade_date"].astype(str).str[:4]
yr = hs.groupby("year").apply(lambda g: g["close"].iloc[-1] / g["close"].iloc[0] - 1, include_groups=False)
print("HS300 年度收益:")
for y, r in yr.items():
    print(f"  {y}: {r:+.2%}")
