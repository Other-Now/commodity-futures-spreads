"""Roll calendar: monotonicity, the calendar offset, and OI-crossover timing."""

from __future__ import annotations

import pandas as pd

from cfs import rolls
from cfs.config import RollConfig
from cfs.store import Store


def _active_expiry_monotonic(cal: pd.DataFrame) -> bool:
    cal = cal.sort_values(["commodity", "trade_date"])
    prev = cal.groupby("commodity")["active_expiry"].shift()
    return bool((cal["active_expiry"] >= prev.fillna(cal["active_expiry"])).all())


def test_calendar_roll_never_rolls_backward(store: Store):
    cal = rolls.build_roll_calendar(store, RollConfig("calendar", offset_days=5))
    assert _active_expiry_monotonic(cal)


def test_oi_roll_never_rolls_backward(store: Store):
    cal = rolls.build_roll_calendar(store, RollConfig("oi"))
    assert _active_expiry_monotonic(cal)


def test_calendar_offset_respected(store: Store):
    """The active contract should have more than offset_days to expiry, except on
    the tail where every live contract is inside the window."""
    offset = 5
    rolls.build_roll_calendar(store, RollConfig("calendar", offset_days=offset))
    q = """
    WITH active AS (
        SELECT rc.commodity, rc.trade_date, b.days_to_expiry,
               (SELECT max(days_to_expiry) FROM bars b2
                WHERE b2.commodity = rc.commodity AND b2.trade_date = rc.trade_date)
               AS max_dte
        FROM roll_calendar rc
        JOIN bars b ON b.commodity = rc.commodity
                   AND b.trade_date = CAST(rc.trade_date AS DATE)
                   AND b.expiry = CAST(rc.active_expiry AS DATE)
    )
    SELECT count(*) AS violations
    FROM active
    WHERE days_to_expiry <= ? AND max_dte > ?
    """
    bad = store.sql(q, [offset, offset])["violations"].iloc[0]
    assert bad == 0


def test_oi_rolls_earlier_than_calendar(store: Store):
    """Liquidity migrates before the calendar cutoff, so OI-crossover should roll
    on or before the calendar rule for the same contract."""
    cal = rolls.roll_dates(rolls.build_roll_calendar(store, RollConfig("calendar", offset_days=5)))
    oi = rolls.roll_dates(rolls.build_roll_calendar(store, RollConfig("oi")))
    merged = cal.merge(oi, on=["commodity", "new_expiry"], suffixes=("_cal", "_oi"))
    assert len(merged) > 0
    assert (merged["roll_date_oi"] <= merged["roll_date_cal"]).all()


def test_every_session_has_exactly_one_active(store: Store):
    cal = rolls.build_roll_calendar(store, RollConfig("oi"))
    dupes = cal.groupby(["commodity", "trade_date"]).size()
    assert (dupes == 1).all()
