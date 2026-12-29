from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from akq.api.services.sanitize import sanitize_data_quality

REPORTS_DIR = Path("reports")


def _reports_dir() -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    return REPORTS_DIR


def list_backtest_reports() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for path in _reports_dir().glob("backtest_compare_*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            data = {}
        # 文件名末尾 YYYYMMDD_HHMMSS；批量 pull 后 mtime 会乱，优先用嵌入时间戳排序
        stem_ts = ""
        parts = path.stem.rsplit("_", 2)
        if len(parts) >= 3 and len(parts[-2]) == 8 and len(parts[-1]) == 6:
            stem_ts = f"{parts[-2]}_{parts[-1]}"
        strat_ids = [
            str(r.get("strategy_id"))
            for r in (data.get("results") or [])
            if r.get("strategy_id") and not str(r.get("strategy_id")).startswith("core_bh_")
            and r.get("strategy_id") != "benchmark"
        ]
        items.append(
            {
                "name": path.name,
                "modified_at": path.stat().st_mtime,
                "report_ts": stem_ts,
                "start_date": data.get("start_date"),
                "end_date": data.get("end_date"),
                "mode": data.get("mode"),
                "strategies": strat_ids,
                "init_cash": data.get("init_cash"),
            }
        )
    items.sort(key=lambda x: (x.get("report_ts") or "", x.get("modified_at") or 0), reverse=True)
    return items


def _resolve_nav_path(raw_path: str) -> Optional[Path]:
    p = Path(raw_path)
    if p.is_file():
        return p
    candidate = _reports_dir() / p.name
    if candidate.is_file():
        return candidate
    candidate = Path(raw_path.replace("\\", "/"))
    if candidate.is_file():
        return candidate
    alt = _reports_dir() / candidate.name
    if alt.is_file():
        return alt
    return None


def _load_nav_csv(path: Path) -> list[dict[str, Any]]:
    df = pd.read_csv(path)
    if df.empty:
        return []
    df["trade_date"] = pd.to_datetime(df["trade_date"]).dt.strftime("%Y-%m-%d")
    df["nav"] = df["nav"].astype(float)
    if "drawdown" not in df.columns:
        peak = df["nav"].cummax()
        df["drawdown"] = (df["nav"] / peak - 1.0).astype(float)
    else:
        df["drawdown"] = df["drawdown"].astype(float)
    return df[["trade_date", "nav", "drawdown"]].to_dict(orient="records")


def load_backtest_report(name: str) -> dict[str, Any]:
    path = _reports_dir() / name
    if not path.is_file() or not name.startswith("backtest_compare_") or not name.endswith(".json"):
        raise FileNotFoundError(f"报告不存在：{name}")

    data = json.loads(path.read_text(encoding="utf-8"))
    nav_series: dict[str, list[dict[str, Any]]] = {}
    nav_paths = data.get("nav_paths") or {}

    for sid, raw in nav_paths.items():
        resolved = _resolve_nav_path(str(raw))
        if resolved is not None:
            nav_series[sid] = _load_nav_csv(resolved)

    for result in data.get("results") or []:
        sid = result.get("strategy_id")
        nav_path = result.get("nav_path")
        if sid and sid not in nav_series and nav_path:
            resolved = _resolve_nav_path(str(nav_path))
            if resolved is not None:
                nav_series[sid] = _load_nav_csv(resolved)

    has_benchmark = any(r.get("strategy_id") == "benchmark" for r in data.get("results") or [])
    if has_benchmark and "benchmark" not in nav_series:
        start = data.get("start_date")
        end = data.get("end_date")
        init_cash = float(data.get("init_cash") or 1_000_000.0)
        if start and end:
            try:
                from akq.backtest.metrics import benchmark_csi300_nav

                bench_df = benchmark_csi300_nav(start, end, init_cash=init_cash)
                bench_df["trade_date"] = pd.to_datetime(bench_df["trade_date"]).dt.strftime("%Y-%m-%d")
                nav_series["benchmark"] = bench_df.to_dict(orient="records")
            except Exception:
                pass

    return {
        "meta": {
            "name": name,
            "start_date": data.get("start_date"),
            "end_date": data.get("end_date"),
            "signal_step": data.get("signal_step") or data.get("rebalance_step"),
            "init_cash": data.get("init_cash"),
            "mode": data.get("mode"),
            "note": data.get("note"),
        },
        "results": data.get("results") or [],
        "navSeries": nav_series,
    }


def load_latest_data_quality() -> Optional[dict[str, Any]]:
    files = sorted(_reports_dir().glob("data_quality_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        return None
    path = files[0]
    data = json.loads(path.read_text(encoding="utf-8"))
    cleaned = sanitize_data_quality(data)
    cleaned["_report_name"] = path.name
    cleaned["_modified_at"] = path.stat().st_mtime
    return cleaned
