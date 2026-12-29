from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

from akq.backtest.metrics import compute_metrics
from akq.signals.strategies import V4_MEAN_REVERT, V1_MOMENTUM, get_strategy
from akq.signals.timing import exposure_from_green_count


def test_exposure_mapping():
    assert exposure_from_green_count(3, 3) == 1.0
    assert exposure_from_green_count(2, 3) == 0.6
    assert exposure_from_green_count(1, 3) == 0.2
    assert exposure_from_green_count(0, 3) == 0.0
    assert exposure_from_green_count(4, 4) == 1.0
    assert exposure_from_green_count(0, 4) == 0.0
    assert exposure_from_green_count(0, 3, floor=0.2) == 0.2
    assert exposure_from_green_count(1, 3, floor=0.2) == 0.2
    assert exposure_from_green_count(2, 3, floor=0.2) == 0.6


def test_v7_dividend_core_registered():
    s = get_strategy("v7")
    assert s.core_weight == 1.0
    assert s.core_index == "csi000922"
    assert s.timing_mode == "v2_floor"
    v8 = get_strategy("v8")
    assert v8.core_weight == 0.95
    assert v8.score_weights.liq_amount_20 == 0.0


def test_v4_weights_differ_from_v1():
    v1 = get_strategy("v1")
    v4 = get_strategy("v4")
    assert v1.score_weights.rev_5 == 0.25
    assert v4.score_weights.rev_5 == 0.8
    assert v4.score_weights.mom_60 == 0.0


def test_v5_core_satellite_spec():
    v5 = get_strategy("v5")
    assert v5.core_weight == 0.7
    assert v5.top_n == 10


def test_v6_easy_care_spec():
    v6 = get_strategy("v6")
    assert v6.core_weight == 0.9
    assert v6.top_n == 3
    assert v6.check_news is True
    assert v6.use_risk_filters is True


def test_compute_metrics_basic():
    dates = pd.date_range("2022-01-01", periods=252, freq="B")
    nav = 1_000_000 * (1 + np.random.default_rng(0).normal(0.0003, 0.01, len(dates))).cumprod()
    df = pd.DataFrame({"trade_date": dates, "nav": nav})
    m = compute_metrics(df, label="test")
    assert "annual_return" in m
    assert "max_drawdown" in m
    assert m["max_drawdown"] <= 0


def test_score_frame_import():
    from akq.signals.pipeline import _score_frame
    from akq.features.factors import zscore

    f = pd.DataFrame(
        {
            "mom_60": [0.1, 0.2, -0.1],
            "mom_120": [0.05, 0.1, 0.0],
            "rev_5": [0.01, -0.02, 0.03],
            "vol_20": [0.02, 0.03, 0.01],
            "liq_amount_20": [1e7, 2e7, 5e6],
        }
    )
    s = _score_frame(f, V4_MEAN_REVERT.score_weights)
    assert len(s) == 3
    assert s.notna().all()
