from __future__ import annotations

from dataclasses import dataclass
from os import getenv
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_ENV_FILE = _PROJECT_ROOT / ".env"

@dataclass(frozen=True)
class Settings:
    mysql_host: str
    mysql_port: int
    mysql_user: str
    mysql_password: str
    mysql_db: str
    mysql_charset: str

    log_level: str
    max_workers: int

    timing_index: str
    data_provider: str
    fee_rate: float
    slippage_bp: int
    min_fee: float
    stamp_tax_rate: float

    rebalance_enabled: bool
    rebalance_weight_threshold: float
    rebalance_exposure_threshold: float
    rebalance_satellite_roster_only: bool

    init_cash: float
    trial_mode: bool
    trial_core_only: bool
    trial_satellite_min_capital: float

    pushplus_enabled: bool
    pushplus_token: str
    pushplus_topic: str


def _get_int(name: str, default: int) -> int:
    v = getenv(name)
    return default if v is None or v == "" else int(v)


def _get_float(name: str, default: float) -> float:
    v = getenv(name)
    return default if v is None or v == "" else float(v)


def _get_bool(name: str, default: bool) -> bool:
    v = getenv(name)
    if v is None or v == "":
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


def get_settings() -> Settings:
    load_dotenv(_ENV_FILE, override=False)
    return Settings(
        mysql_host=getenv("AKQ_MYSQL_HOST", "127.0.0.1"),
        mysql_port=_get_int("AKQ_MYSQL_PORT", 3306),
        mysql_user=getenv("AKQ_MYSQL_USER", "root"),
        mysql_password=getenv("AKQ_MYSQL_PASSWORD", ""),
        mysql_db=getenv("AKQ_MYSQL_DB", "akq"),
        mysql_charset=getenv("AKQ_MYSQL_CHARSET", "utf8mb4"),
        log_level=getenv("AKQ_LOG_LEVEL", "INFO"),
        max_workers=_get_int("AKQ_MAX_WORKERS", 4),
        timing_index=getenv("AKQ_TIMING_INDEX", "sh000300"),
        data_provider=getenv("AKQ_DATA_PROVIDER", "tushare").lower(),
        fee_rate=_get_float("AKQ_FEE_RATE", 0.0003),
        slippage_bp=_get_int("AKQ_SLIPPAGE_BP", 5),
        min_fee=_get_float("AKQ_MIN_FEE", 5.0),
        stamp_tax_rate=_get_float("AKQ_STAMP_TAX", 0.0005),
        rebalance_enabled=_get_bool("AKQ_REBALANCE_ENABLED", True),
        rebalance_weight_threshold=_get_float("AKQ_REBALANCE_WEIGHT_THRESHOLD", 0.03),
        rebalance_exposure_threshold=_get_float("AKQ_REBALANCE_EXPOSURE_THRESHOLD", 0.05),
        rebalance_satellite_roster_only=_get_bool("AKQ_REBALANCE_SATELLITE_ROSTER_ONLY", True),
        init_cash=_get_float("AKQ_INIT_CASH", 50_000.0),
        trial_mode=_get_bool("AKQ_TRIAL_MODE", True),
        trial_core_only=_get_bool("AKQ_TRIAL_CORE_ONLY", True),
        trial_satellite_min_capital=_get_float("AKQ_TRIAL_SATELLITE_MIN_CAPITAL", 150_000.0),
        pushplus_enabled=_get_bool("AKQ_PUSHPLUS_ENABLED", False),
        pushplus_token=getenv("AKQ_PUSHPLUS_TOKEN", "") or "",
        pushplus_topic=getenv("AKQ_PUSHPLUS_TOPIC", "") or "",
    )


def mysql_url() -> str:
    s = get_settings()
    pwd = quote_plus(s.mysql_password)
    user = quote_plus(s.mysql_user)
    return (
        f"mysql+pymysql://{user}:{pwd}@{s.mysql_host}:{s.mysql_port}/"
        f"{s.mysql_db}?charset={s.mysql_charset}"
    )
