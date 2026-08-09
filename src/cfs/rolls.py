"""Build the roll calendar: for every session, which contract is 'the'
continuous contract.

The heavy set work (ranking contracts, pairing front/second) lives in SQL. The
roll itself is a small sequential state machine — 'once you've rolled, don't
roll back' is inherently path-dependent — so it lives here in Python and is fed
back into DuckDB as the ``roll_calendar`` view for the SQL adjustment stage.
"""

from __future__ import annotations

import pandas as pd

from cfs.config import RollConfig
from cfs.store import Store

_CONTRACTS_SQL = """
SELECT commodity, trade_date, expiry, open_interest, days_to_expiry, contract_rank
FROM contracts
ORDER BY commodity, trade_date, expiry
"""


def build_roll_calendar(store: Store, config: RollConfig) -> pd.DataFrame:
    """Return (and register as ``roll_calendar``) the active contract per
    ``(commodity, trade_date)`` under ``config``.

    - ``calendar``: the nearest contract with more than ``offset_days`` left.
      Stateless and monotonic because expiries only ever advance.
    - ``oi``: start on the front month; step to the second the first day its
      open interest exceeds the front's by ``min_oi_ratio``, then ride it down
      the curve. Path-dependent, so it never rolls back.
    """
    df = store.sql(_CONTRACTS_SQL)
    out: list[dict] = []

    for commodity, g in df.groupby("commodity", sort=True):
        active = None
        for trade_date, day in g.groupby("trade_date", sort=True):
            day = day.sort_values("expiry")
            expiries = day["expiry"].tolist()
            oi = dict(zip(day["expiry"], day["open_interest"]))
            dte = dict(zip(day["expiry"], day["days_to_expiry"]))

            if config.method == "calendar":
                eligible = [e for e in expiries if dte[e] > config.offset_days]
                # Fall back to the furthest available contract only if every
                # live contract is already inside the roll window.
                active = eligible[0] if eligible else expiries[-1]
            else:  # open-interest crossover
                front = expiries[0]
                second = expiries[1] if len(expiries) > 1 else None
                if active is None or active not in expiries:
                    active = front
                if (
                    active == front
                    and second is not None
                    and oi[second] > oi[front] * config.min_oi_ratio
                ):
                    active = second

            out.append(
                {
                    "commodity": commodity,
                    "trade_date": trade_date,
                    "active_expiry": active,
                }
            )

    cal = pd.DataFrame(out, columns=["commodity", "trade_date", "active_expiry"])
    store.register("roll_calendar", cal)
    return cal


def roll_dates(calendar: pd.DataFrame) -> pd.DataFrame:
    """The sessions where the active contract changes — the roll seams."""
    cal = calendar.sort_values(["commodity", "trade_date"]).copy()
    cal["prev_expiry"] = cal.groupby("commodity")["active_expiry"].shift()
    rolls = cal[
        cal["prev_expiry"].notna()
        & (cal["active_expiry"] != cal["prev_expiry"])
    ]
    return rolls[["commodity", "trade_date", "prev_expiry", "active_expiry"]].rename(
        columns={"trade_date": "roll_date", "active_expiry": "new_expiry"}
    )
