
def test_factors_exist_for_date_min_rows():
    from akq.features.factors import DEFAULT_MIN_FACTOR_ROWS, factors_exist_for_date

    assert DEFAULT_MIN_FACTOR_ROWS == 4000
    # 无 DB 时不测集成；仅验证函数可导入
    assert callable(factors_exist_for_date)


def test_compute_factors_skip_when_exists(monkeypatch):
    from akq.features import factors as mod

    monkeypatch.setattr(mod, "factors_exist_for_date", lambda d, min_rows=4000: True)
    called = {"upsert": False}

    def _fail(*args, **kwargs):
        called["upsert"] = True
        return 0

    monkeypatch.setattr(mod, "db_read_sql", _fail)
    n = mod.compute_factors_for_date("20260707", force=False)
    assert n == 0
    assert called["upsert"] is False


def test_compute_factors_force_when_exists(monkeypatch):
    from akq.features import factors as mod

    monkeypatch.setattr(mod, "factors_exist_for_date", lambda d, min_rows=4000: True)
    monkeypatch.setattr(mod, "db_read_sql", lambda *a, **k: __import__("pandas").DataFrame())
    n = mod.compute_factors_for_date("20260707", force=True)
    assert n == 0
