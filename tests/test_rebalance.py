
def test_rebalance_core_hold_when_delta_small():
    from akq.signals.rebalance import RebalanceSettings, compute_rebalance_plan

    prev = [
        {"symbol": "IDX:sh000300", "target_weight": 0.54},
        {"symbol": "688146", "target_weight": 0.02},
        {"symbol": "603986", "target_weight": 0.02},
        {"symbol": "300489", "target_weight": 0.02},
    ]
    curr = [
        {"symbol": "IDX:sh000300", "target_weight": 0.55},
        {"symbol": "688146", "target_weight": 0.02},
        {"symbol": "603986", "target_weight": 0.02},
        {"symbol": "300489", "target_weight": 0.02},
    ]
    settings = RebalanceSettings(
        enabled=True,
        weight_threshold=0.03,
        exposure_threshold=0.05,
        satellite_roster_only=True,
    )
    actions, summary = compute_rebalance_plan(curr, prev, core_weight=0.9, settings=settings)
    by_sym = {a.symbol: a for a in actions}
    assert by_sym["IDX:sh000300"].trade_required is False
    assert all(by_sym[s].trade_required is False for s in ("688146", "603986", "300489"))
    assert summary["trade_count"] == 0


def test_rebalance_core_adjust_when_exposure_changes():
    from akq.signals.rebalance import RebalanceSettings, compute_rebalance_plan

    prev = [
        {"symbol": "IDX:sh000300", "target_weight": 0.54},
        {"symbol": "688146", "target_weight": 0.02},
    ]
    curr = [
        {"symbol": "IDX:sh000300", "target_weight": 0.72},
        {"symbol": "688146", "target_weight": 0.08},
    ]
    settings = RebalanceSettings(enabled=True, exposure_threshold=0.05, satellite_roster_only=True)
    actions, summary = compute_rebalance_plan(curr, prev, core_weight=0.9, settings=settings)
    by_sym = {a.symbol: a for a in actions}
    assert by_sym["IDX:sh000300"].trade_required is True
    assert by_sym["688146"].trade_required is False
    assert summary["trade_count"] == 1


def test_rebalance_satellite_roster_change():
    from akq.signals.rebalance import RebalanceSettings, compute_rebalance_plan

    prev = [
        {"symbol": "IDX:sh000300", "target_weight": 0.54},
        {"symbol": "688146", "target_weight": 0.02},
        {"symbol": "603986", "target_weight": 0.02},
        {"symbol": "300489", "target_weight": 0.02},
    ]
    curr = [
        {"symbol": "IDX:sh000300", "target_weight": 0.54},
        {"symbol": "688146", "target_weight": 0.02},
        {"symbol": "603986", "target_weight": 0.02},
        {"symbol": "000001", "target_weight": 0.02},
    ]
    settings = RebalanceSettings(enabled=True, satellite_roster_only=True)
    actions, summary = compute_rebalance_plan(curr, prev, core_weight=0.9, settings=settings)
    by_sym = {a.symbol: a for a in actions}
    assert by_sym["300489"].action == "sell"
    assert by_sym["300489"].trade_required is True
    assert by_sym["000001"].action == "buy"
    assert by_sym["000001"].trade_required is True
    assert by_sym["688146"].trade_required is False
    assert summary["roster_changed"] is True
    assert summary["trade_count"] == 2


def test_rebalance_first_signal_all_trade():
    from akq.signals.rebalance import compute_rebalance_plan

    curr = [{"symbol": "IDX:sh000300", "target_weight": 0.54}]
    actions, summary = compute_rebalance_plan(curr, None, core_weight=0.9)
    assert all(a.trade_required for a in actions)
    assert summary["trade_count"] == 1
