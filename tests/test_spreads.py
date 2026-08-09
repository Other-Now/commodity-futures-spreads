"""Spread construction: calendar and inter-commodity."""

from __future__ import annotations

import numpy as np

from cfs import spreads
from cfs.store import Store


def test_calendar_spread_is_front_minus_second(store: Store):
    df = spreads.calendar_spread(store)
    assert (df["front_expiry"] < df["second_expiry"]).all()
    assert np.allclose(df["spread"], df["front_settle"] - df["second_settle"])


def test_inter_commodity_ratio(store: Store):
    df = spreads.inter_commodity_spread(store, "GOLD", "SILVER", method="ratio")
    assert len(df) > 0
    assert np.allclose(df["spread"], df["base_settle"] / df["quote_settle"])
    assert (df["spread"] > 0).all()


def test_inter_commodity_difference_multiplier(store: Store):
    df = spreads.inter_commodity_spread(
        store, "GOLD", "SILVER", method="difference", multiplier=0.8
    )
    assert np.allclose(df["spread"], df["base_settle"] - 0.8 * df["quote_settle"])


def test_ratio_inverts(store: Store):
    gs = spreads.inter_commodity_spread(store, "GOLD", "SILVER", method="ratio")
    sg = spreads.inter_commodity_spread(store, "SILVER", "GOLD", method="ratio")
    merged = gs.merge(sg, on="trade_date", suffixes=("_gs", "_sg"))
    assert np.allclose(merged["spread_gs"] * merged["spread_sg"], 1.0)
