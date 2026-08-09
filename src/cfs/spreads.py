"""Spread construction — pure SQL over the store's views.

* **Calendar spread** — front month minus second month on the same commodity.
  Sign convention: positive = backwardation (front richer than deferred),
  negative = contango. Built straight off the ``front_second`` view.
* **Inter-commodity spread** — two different products, as a difference
  (``base - multiplier * quote``) or a ratio (``base / quote``). Gold/silver is
  the canonical ratio. Built off front-month settles.

To define a new spread, add a query here (or a ``.sql`` file) — the views give
you front/second/rank-N contracts for free.
"""

from __future__ import annotations

from typing import Literal

import pandas as pd

from cfs.store import Store

SpreadType = Literal["difference", "ratio"]

_CALENDAR_SQL = """
SELECT
    commodity,
    trade_date,
    front_expiry,
    second_expiry,
    front_settle,
    second_settle,
    front_settle - second_settle AS spread
FROM front_second
WHERE second_settle IS NOT NULL
ORDER BY commodity, trade_date
"""


def calendar_spread(store: Store) -> pd.DataFrame:
    """Front-minus-second calendar spread for every commodity."""
    return store.sql(_CALENDAR_SQL)


def inter_commodity_spread(
    store: Store,
    base: str,
    quote: str,
    method: SpreadType = "ratio",
    multiplier: float = 1.0,
) -> pd.DataFrame:
    """Front-month inter-commodity spread ``base`` vs ``quote``.

    ``method="ratio"`` returns ``base/quote`` (e.g. the gold/silver ratio);
    ``method="difference"`` returns ``base - multiplier*quote`` (use the
    multiplier to put the legs on a comparable notional).
    """
    if method == "ratio":
        spread_expr = "b.settle / q.settle"
    elif method == "difference":
        spread_expr = f"b.settle - {float(multiplier)} * q.settle"
    else:
        raise ValueError(f"unknown spread method: {method!r}")

    sql = f"""
    WITH fm AS (
        SELECT commodity, trade_date, settle
        FROM contracts
        WHERE contract_rank = 1
    )
    SELECT
        b.trade_date,
        b.settle           AS base_settle,
        q.settle           AS quote_settle,
        {spread_expr}      AS spread
    FROM fm b
    JOIN fm q ON q.trade_date = b.trade_date
    WHERE b.commodity = ? AND q.commodity = ?
    ORDER BY b.trade_date
    """
    return store.sql(sql, [base.upper(), quote.upper()])
