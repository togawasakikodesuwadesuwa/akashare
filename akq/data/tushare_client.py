from __future__ import annotations

import logging
import time
from os import getenv

import tushare as ts

log = logging.getLogger("akq.data.tushare_client")

_PRO = None


def get_tushare_token() -> str:
    token = getenv("TUSHARE_TOKEN", "").strip()
    if not token:
        raise RuntimeError("未设置 TUSHARE_TOKEN，请在 .env 中配置。")
    return token


def get_pro():
    """返回已认证的 Tushare pro_api 实例（进程内单例）。"""
    global _PRO
    if _PRO is None:
        ts.set_token(get_tushare_token())
        _PRO = ts.pro_api()
        log.info("Tushare Pro 已初始化（token ...%s）", get_tushare_token()[-8:])
    return _PRO


_INDEX_TS_OVERRIDES: dict[str, str] = {
    "csi000922": "000922.CSI",  # 中证红利
    "csi932000": "932000.CSI",  # 中证红利低波
}


def index_code_to_ts_code(index_code: str) -> str:
    """sh000300 -> 000300.SH；csi000922 -> 000922.CSI"""
    code = index_code.strip().lower()
    if code in _INDEX_TS_OVERRIDES:
        return _INDEX_TS_OVERRIDES[code]
    if code.startswith("sh"):
        return f"{code[2:]}.SH"
    if code.startswith("sz"):
        return f"{code[2:]}.SZ"
    if code.startswith("csi"):
        num = code[3:]
        return f"{num}.CSI"
    if "." in code:
        return code.upper()
    return f"{code}.SH"


def ts_code_to_symbol(ts_code: str) -> str:
    return str(ts_code).split(".")[0].zfill(6)


def infer_exchange(symbol: str) -> str:
    sym = str(symbol).zfill(6)
    if sym.startswith("6"):
        return "SH"
    if sym.startswith(("0", "3")):
        return "SZ"
    if sym.startswith(("4", "8")):
        return "BJ"
    return ""


def _rate_limit_wait(msg: str) -> float:
    if "小时" in msg or "hour" in msg.lower():
        return 62.0
    if "分钟" in msg or "minute" in msg.lower():
        return 12.0
    return 3.0


def _is_hourly_rate_limit(msg: str) -> bool:
    return "小时" in msg or "hour" in msg.lower()


def call_pro(name: str, **kwargs):
    """带限频退避的 Tushare 调用。"""
    pro = get_pro()
    fn = getattr(pro, name)
    last_err: Exception | None = None
    hourly_hits = 0
    for attempt in range(6):
        try:
            return fn(**kwargs)
        except Exception as e:
            last_err = e
            msg = str(e)
            if "频次" in msg or "频率" in msg or "frequency" in msg.lower():
                if _is_hourly_rate_limit(msg):
                    hourly_hits += 1
                    if hourly_hits >= 2:
                        log.warning("Tushare 小时级限频 [%s]，停止重试", name)
                        break
                wait = _rate_limit_wait(msg)
                log.warning("Tushare 限频 [%s] 第%s次，等待 %.0fs", name, attempt + 1, wait)
                time.sleep(wait)
            elif attempt < 5:
                time.sleep(min(2**attempt, 15))
            else:
                break
    assert last_err is not None
    raise last_err
