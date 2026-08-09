"""Data-quality checks: clean data passes; injected defects are caught."""

from __future__ import annotations

import pandas as pd

from cfs import validate
from cfs.store import Store


def _store_from_rows(tmp_path, rows: list[dict]) -> Store:
    """A Store backed by an in-memory raw_bars built from explicit rows."""
    s = Store(parquet_root=tmp_path / "empty")  # empty lake
    df = pd.DataFrame(rows)
    s.con.register("raw_bars_src", df)
    s.con.execute(
        """
        CREATE OR REPLACE VIEW raw_bars AS
        SELECT CAST(trade_date AS DATE) AS trade_date, commodity,
               CAST(expiry AS DATE) AS expiry,
               CAST(open AS DOUBLE) AS open, CAST(high AS DOUBLE) AS high,
               CAST(low AS DOUBLE) AS low, CAST(close AS DOUBLE) AS close,
               CAST(settle AS DOUBLE) AS settle,
               CAST(volume AS BIGINT) AS volume,
               CAST(open_interest AS BIGINT) AS open_interest
        FROM raw_bars_src
        """
    )
    s._load_sql("views.sql")
    return s


def _row(commodity, date, expiry, close, **kw):
    r = dict(
        trade_date=date, commodity=commodity, expiry=expiry,
        open=close, high=close, low=close, close=close,
        settle=close, volume=100, open_interest=1000,
    )
    r.update(kw)
    return r


def test_clean_synthetic_data_has_no_issues(store: Store):
    issues = validate.run_all(store)
    assert issues.empty, issues.to_string()


def test_detects_duplicate_row(tmp_path):
    dup = _row("GOLD", "2024-01-01", "2024-02-05", 100.0)
    s = _store_from_rows(tmp_path, [dup, dict(dup)])
    issues = validate.run_all(s)
    assert (issues["check"] == "duplicate_row").any()


def test_detects_crossed_ohlc(tmp_path):
    bad = _row("GOLD", "2024-01-01", "2024-02-05", 100.0, high=90.0, low=110.0)
    s = _store_from_rows(tmp_path, [bad])
    issues = validate.run_all(s)
    assert (issues["check"] == "price_sanity").any()


def test_detects_session_gap(tmp_path):
    # Mon 2024-01-01 and Wed 2024-01-03 present; Tue 2024-01-02 missing.
    rows = [
        _row("GOLD", "2024-01-01", "2024-02-05", 100.0),
        _row("GOLD", "2024-01-03", "2024-02-05", 101.0),
    ]
    s = _store_from_rows(tmp_path, rows)
    issues = validate.run_all(s)
    gaps = issues[issues["check"] == "session_gap"]
    assert (gaps["ref"] == "2024-01-02").any()


def test_holiday_suppression(tmp_path):
    rows = [
        _row("GOLD", "2024-01-01", "2024-02-05", 100.0),
        _row("GOLD", "2024-01-03", "2024-02-05", 101.0),
    ]
    s = _store_from_rows(tmp_path, rows)
    issues = validate.run_all(s, holidays=["2024-01-02"])
    assert not (issues["check"] == "session_gap").any()


def test_summary_counts(tmp_path):
    dup = _row("GOLD", "2024-01-01", "2024-02-05", 100.0)
    s = _store_from_rows(tmp_path, [dup, dict(dup)])
    issues = validate.run_all(s)
    summ = validate.summary(issues)
    assert summ.set_index("check").loc["duplicate_row", "n"] >= 1
