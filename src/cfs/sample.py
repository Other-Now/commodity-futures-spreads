"""Synthetic MCX-style bhavcopy generator.

Real MCX daily bhavcopy is free and contract-wise (it carries expiry and open
interest), but a repo shouldn't depend on a live download to be testable. This
module produces a *realistic* stand-in: a chain of monthly contracts per
commodity where price carries along the curve (contango/backwardation) and open
interest migrates from the front month to the next as expiry approaches — which
is exactly what makes both roll rules (calendar and OI-crossover) fire.

The output columns match a bhavcopy, so :mod:`cfs.ingest` consumes it unchanged.
Point the ingester at real bhavcopy CSVs and nothing downstream cares.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class CommoditySpec:
    name: str
    spot0: float          # starting spot level
    ann_vol: float        # annualised vol of the spot GBM
    carry: float          # annualised cost-of-carry: >0 contango, <0 backwardation
    expiry_day: int       # nominal day-of-month the contract expires
    base_oi: int          # peak open-interest scale for the product
    tick: float           # price rounding


DEFAULT_SPECS: tuple[CommoditySpec, ...] = (
    # Bullion: mild contango, deep liquidity, mid-month expiry.
    CommoditySpec("GOLD", 62000.0, 0.14, 0.05, 5, 45_000, 1.0),
    CommoditySpec("SILVER", 74000.0, 0.24, 0.06, 5, 30_000, 1.0),
    # Energy: often backwardated, expiry later in the month.
    CommoditySpec("CRUDEOIL", 6300.0, 0.35, -0.08, 19, 40_000, 1.0),
)


def _prev_business_day(ts: pd.Timestamp) -> pd.Timestamp:
    while ts.weekday() >= 5:  # Sat/Sun -> previous Friday
        ts -= pd.Timedelta(days=1)
    return ts


def _monthly_expiries(
    start: pd.Timestamp, end: pd.Timestamp, day: int
) -> list[pd.Timestamp]:
    """Nominal day-of-month expiries, snapped back to a business day, spanning a
    little past ``end`` so the last sessions still have forward contracts."""
    expiries: list[pd.Timestamp] = []
    cursor = pd.Timestamp(year=start.year, month=start.month, day=1)
    stop = end + pd.DateOffset(months=6)
    while cursor <= stop:
        nominal = cursor.replace(day=min(day, cursor.days_in_month))
        expiries.append(_prev_business_day(nominal))
        cursor += pd.DateOffset(months=1)
    return expiries


def _oi_profile(dte: np.ndarray, base: int) -> np.ndarray:
    """Open interest as a function of days-to-expiry.

    Peaks ~35 days out and decays toward expiry (positions roll away) and far
    out (contract not yet active). This shape is what drives the OI crossover:
    the front's OI is falling into expiry while the second's is still rising.
    """
    bell = np.exp(-((dte - 35.0) / 26.0) ** 2)
    near_expiry_decay = np.clip(dte / 12.0, 0.05, 1.0)  # thin out the last ~2wks
    return (base * bell * near_expiry_decay).astype(np.int64)


def generate(
    start: str = "2024-01-01",
    end: str = "2024-12-31",
    specs: tuple[CommoditySpec, ...] = DEFAULT_SPECS,
    horizon_days: int = 150,
    seed: int = 7,
) -> pd.DataFrame:
    """Generate a synthetic bhavcopy DataFrame in canonical column order."""
    rng = np.random.default_rng(seed)
    sessions = pd.bdate_range(start, end)
    start_ts, end_ts = pd.Timestamp(start), pd.Timestamp(end)

    rows: list[dict] = []
    for spec in specs:
        expiries = _monthly_expiries(start_ts, end_ts, spec.expiry_day)

        # One GBM spot path for the product, shared across its contracts.
        dt = 1.0 / 252.0
        shocks = rng.normal(0.0, 1.0, size=len(sessions))
        log_ret = (-0.5 * spec.ann_vol**2) * dt + spec.ann_vol * np.sqrt(dt) * shocks
        spot = spec.spot0 * np.exp(np.cumsum(log_ret))

        # Stable per-contract idiosyncratic offset so a given contract's basis
        # is consistent day to day rather than pure noise.
        contract_bias = {
            e: rng.normal(0.0, spec.spot0 * 0.0009) for e in expiries
        }

        for i, session in enumerate(sessions):
            s = spot[i]
            for exp in expiries:
                dte = (exp - session).days
                if dte < 0 or dte > horizon_days:
                    continue
                carry_mult = np.exp(spec.carry * dte / 365.0)
                close = s * carry_mult + contract_bias[exp]
                intraday = abs(rng.normal(0.0, s * spec.ann_vol * np.sqrt(dt)))
                open_ = close - rng.normal(0.0, intraday * 0.5)
                high = max(open_, close) + abs(rng.normal(0.0, intraday * 0.4))
                low = min(open_, close) - abs(rng.normal(0.0, intraday * 0.4))
                oi = int(_oi_profile(np.array([dte]), spec.base_oi)[0])
                vol = int(oi * rng.uniform(0.15, 0.55)) if oi > 0 else 0

                def r(x: float) -> float:
                    return round(x / spec.tick) * spec.tick

                rows.append(
                    {
                        "trade_date": session.date().isoformat(),
                        "commodity": spec.name,
                        "expiry": exp.date().isoformat(),
                        "open": r(open_),
                        "high": r(high),
                        "low": r(low),
                        "close": r(close),
                        "settle": r(close),
                        "volume": vol,
                        "open_interest": oi,
                    }
                )

    df = pd.DataFrame(rows)
    return df.sort_values(["commodity", "trade_date", "expiry"]).reset_index(drop=True)
