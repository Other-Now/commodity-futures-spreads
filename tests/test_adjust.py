"""Back-adjustment: the invariants that make a continuous series trustworthy."""

from __future__ import annotations

import numpy as np

from cfs import adjust, rolls
from cfs.config import AdjustConfig, RollConfig
from cfs.store import Store


def _continuous(store: Store, roll: str, adj: str):
    rolls.build_roll_calendar(store, RollConfig(roll))
    return adjust.continuous_series(store, AdjustConfig(adj))


def test_difference_adjust_constant_within_segment(store: Store):
    df = _continuous(store, "calendar", "difference")
    offset = df["settle"] - df["raw_settle"]
    # per (commodity, segment) the additive offset must be flat
    spread = offset.groupby([df["commodity"], df["segment_id"]]).agg(lambda s: s.max() - s.min())
    assert spread.abs().max() < 1e-6


def test_most_recent_segment_is_unadjusted(store: Store):
    df = _continuous(store, "calendar", "difference")
    for _, g in df.groupby("commodity"):
        last = g.loc[g["segment_id"] == g["segment_id"].max()]
        assert np.allclose(last["adj_diff"], 0.0)
        assert np.allclose(last["settle"], last["raw_settle"])


def test_ratio_adjust_positive_and_terminal_identity(store: Store):
    df = _continuous(store, "calendar", "ratio")
    assert (df["adj_ratio"] > 0).all()
    for _, g in df.groupby("commodity"):
        last = g.loc[g["segment_id"] == g["segment_id"].max()]
        assert np.allclose(last["adj_ratio"], 1.0)


def test_none_method_is_raw(store: Store):
    df = _continuous(store, "calendar", "none")
    assert np.allclose(df["settle"], df["raw_settle"])


def test_difference_seam_step_equals_contract_gap(store: Store):
    """The Panama invariant: at each roll the step in the additive adjustment
    must equal the actual price gap between the two contracts on the overlap
    day. This is exactly what makes the stitched series continuous."""
    df = _continuous(store, "calendar", "difference")
    seg = (
        df.groupby(["commodity", "segment_id"])
        .agg(adj_diff=("adj_diff", "first"),
             expiry=("expiry", "first"),
             roll_date=("trade_date", "min"))
        .reset_index()
    )
    def settle_on(commodity, date, expiry):
        r = store.sql(
            """SELECT settle FROM bars
               WHERE commodity=? AND trade_date=? AND CAST(expiry AS DATE)=CAST(? AS DATE)""",
            [commodity, date, expiry],
        )["settle"]
        return None if r.empty else float(r.iloc[0])

    checked = 0
    for commodity, g in seg.groupby("commodity"):
        g = g.sort_values("segment_id").reset_index(drop=True)
        for i in range(1, len(g)):
            roll_date = g.loc[i, "roll_date"]
            prev = store.sql(
                "SELECT max(trade_date) AS d FROM bars WHERE commodity=? AND trade_date<?",
                [commodity, roll_date],
            )["d"].iloc[0]
            old_settle = settle_on(commodity, prev, g.loc[i - 1, "expiry"])
            new_settle = settle_on(commodity, prev, g.loc[i, "expiry"])
            if old_settle is None or new_settle is None:
                continue  # new contract didn't trade on the overlap day
            gap = new_settle - old_settle
            step = g.loc[i - 1, "adj_diff"] - g.loc[i, "adj_diff"]
            assert abs(step - gap) < 1e-6, (commodity, roll_date, step, gap)
            checked += 1
    assert checked > 0


def test_series_covers_every_session(store: Store):
    df = _continuous(store, "oi", "ratio")
    cal = rolls.build_roll_calendar(store, RollConfig("oi"))
    # one continuous row per (commodity, session) present in the roll calendar
    assert len(df) == len(cal)
