"""盘中实时行情：优先腾讯行情 HTTP（无需积分），失败再试 Tushare。"""

from __future__ import annotations

import logging
import urllib.request
from dataclasses import dataclass
from typing import Iterable, Optional

log = logging.getLogger("akq.data.realtime")


@dataclass(frozen=True)
class Quote:
    symbol: str
    name: str
    price: float
    pre_close: float
    pct_chg: float  # 相对昨收，单位 %
    source: str


def symbol_to_tencent_code(symbol: str) -> str:
    sym = str(symbol).zfill(6)
    if sym.startswith(("5", "6", "9")):
        return f"sh{sym}"
    return f"sz{sym}"


def symbol_to_ts_code(symbol: str) -> str:
    sym = str(symbol).zfill(6)
    if sym.startswith(("5", "6", "9")):
        return f"{sym}.SH"
    return f"{sym}.SZ"


def _parse_tencent_line(line: str) -> Optional[Quote]:
    # v_sh601899="1~紫金矿业~601899~32.22~31.50~..."
    line = line.strip()
    if not line or "=" not in line:
        return None
    _, _, rest = line.partition("=")
    rest = rest.strip().strip(";").strip('"')
    parts = rest.split("~")
    if len(parts) < 5:
        return None
    try:
        name = parts[1]
        symbol = str(parts[2]).zfill(6)
        price = float(parts[3] or 0)
        pre_close = float(parts[4] or 0)
    except (ValueError, IndexError):
        return None
    if price <= 0 or pre_close <= 0:
        return None
    pct = (price - pre_close) / pre_close * 100.0
    return Quote(
        symbol=symbol,
        name=name,
        price=price,
        pre_close=pre_close,
        pct_chg=pct,
        source="tencent",
    )


def fetch_quotes_tencent(symbols: Iterable[str]) -> dict[str, Quote]:
    codes = [symbol_to_tencent_code(s) for s in symbols]
    if not codes:
        return {}
    url = "https://qt.gtimg.cn/q=" + ",".join(codes)
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 AkQ-intraday/1.0"},
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        raw = resp.read().decode("gbk", errors="replace")
    out: dict[str, Quote] = {}
    for line in raw.splitlines():
        q = _parse_tencent_line(line)
        if q:
            out[q.symbol] = q
    return out


def fetch_quotes_tushare(symbols: Iterable[str]) -> dict[str, Quote]:
    """尽力调用 Tushare 实时接口；权限不足时返回空。"""
    try:
        import tushare as ts

        from akq.data.tushare_client import get_tushare_token

        ts.set_token(get_tushare_token())
    except Exception as e:
        log.debug("Tushare 初始化失败，跳过：%s", e)
        return {}

    syms = [str(s).zfill(6) for s in symbols]
    out: dict[str, Quote] = {}

    # 新版 realtime_quote（部分积分档位才有）
    try:
        pro = ts.pro_api()
        ts_codes = ",".join(symbol_to_ts_code(s) for s in syms)
        df = pro.realtime_quote(ts_code=ts_codes)
        if df is not None and not df.empty:
            for _, row in df.iterrows():
                ts_code = str(row.get("ts_code") or "")
                symbol = ts_code.split(".")[0].zfill(6)
                price = float(row.get("price") or row.get("close") or 0)
                pre = float(row.get("pre_close") or 0)
                if price <= 0 or pre <= 0:
                    continue
                pct = float(row.get("pct_chg") or (price - pre) / pre * 100.0)
                out[symbol] = Quote(
                    symbol=symbol,
                    name=str(row.get("name") or symbol),
                    price=price,
                    pre_close=pre,
                    pct_chg=pct,
                    source="tushare",
                )
            if out:
                return out
    except Exception as e:
        log.debug("tushare realtime_quote 不可用：%s", e)

    # 旧版 get_realtime_quotes（6 位代码）
    try:
        df = ts.get_realtime_quotes(syms)
        if df is None or df.empty:
            return out
        for _, row in df.iterrows():
            symbol = str(row.get("code") or "").zfill(6)
            price = float(row.get("price") or 0)
            pre = float(row.get("pre_close") or 0)
            if price <= 0 or pre <= 0:
                continue
            out[symbol] = Quote(
                symbol=symbol,
                name=str(row.get("name") or symbol),
                price=price,
                pre_close=pre,
                pct_chg=(price - pre) / pre * 100.0,
                source="tushare_legacy",
            )
    except Exception as e:
        log.debug("tushare get_realtime_quotes 不可用：%s", e)
    return out


def fetch_quotes(symbols: Iterable[str]) -> dict[str, Quote]:
    syms = sorted({str(s).zfill(6) for s in symbols if s})
    if not syms:
        return {}
    try:
        quotes = fetch_quotes_tencent(syms)
        if quotes:
            missing = [s for s in syms if s not in quotes]
            if missing:
                log.warning("腾讯行情缺失 %d 只：%s", len(missing), ",".join(missing[:8]))
            return quotes
    except Exception as e:
        log.warning("腾讯行情失败：%s", e)

    quotes = fetch_quotes_tushare(syms)
    if not quotes:
        log.warning("实时行情全部失败，symbols=%s", ",".join(syms))
    return quotes
