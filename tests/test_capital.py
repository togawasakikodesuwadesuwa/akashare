
def test_trial_5w_core_only():
    from akq.capital.constraints import apply_capital_constraints, build_capital_plan

    rows = [
        {
            "strategy_id": "v6",
            "trade_date": "2026-07-07",
            "symbol": "IDX:sh000300",
            "score": 0.0,
            "target_weight": 0.54,
            "reason": "core",
            "meta": None,
        },
        {
            "strategy_id": "v6",
            "trade_date": "2026-07-07",
            "symbol": "603986",
            "score": 1.0,
            "target_weight": 0.02,
            "reason": "satellite",
            "meta": None,
        },
    ]
    plan = build_capital_plan(rows, exposure=0.6, core_weight=0.9, init_cash=50_000.0)
    assert plan.core_only is True
    assert plan.trial_mode is True
    assert "603986" in plan.skipped_satellites


def test_min_capital_for_lot():
    from akq.capital.constraints import min_capital_for_lot

    assert min_capital_for_lot(80.0, 0.02) == 400_000.0
    assert min_capital_for_lot(20.0, 0.02) == 100_000.0
