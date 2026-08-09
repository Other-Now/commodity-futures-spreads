"""Back-adjusted continuous series, built in SQL from the roll calendar.

Given ``roll_calendar`` (see :mod:`cfs.rolls`) this stitches the active
contract's bars into one continuous series and removes the price gap at each
roll seam:

* **difference** (Panama / back-adjustment) — subtract the cumulative seam gap
  from all prior history. The most recent segment keeps raw prices; older bars
  are shifted so price *changes* are continuous. Use for additive work (spreads).
* **ratio** — scale prior history by the cumulative seam ratio, so percentage
  *returns* are continuous. Use for return/vol work.
* **none** — raw active contract with visible jumps at each roll.

The whole thing is one window-function query so it stays inspectable.
"""

from __future__ import annotations

import pandas as pd

from cfs.config import AdjustConfig
from cfs.store import Store

# Per-method price expression. `sa.adj_diff` / `sa.adj_ratio` are the cumulative
# adjustments for a bar's segment; the most recent segment gets 0 / 1.
_PRICE_EXPR = {
    "none": "s.{col}",
    "difference": "s.{col} + sa.adj_diff",
    "ratio": "s.{col} * sa.adj_ratio",
}


def _build_query(method: str) -> str:
    price = lambda col: _PRICE_EXPR[method].format(col=col)  # noqa: E731
    return f"""
    WITH active AS (
        SELECT
            rc.commodity,
            CAST(rc.trade_date AS DATE)     AS trade_date,
            CAST(rc.active_expiry AS DATE)  AS active_expiry,
            b.open, b.high, b.low, b.close, b.settle,
            b.volume, b.open_interest
        FROM roll_calendar rc
        JOIN bars b
          ON b.commodity  = rc.commodity
         AND b.trade_date = CAST(rc.trade_date AS DATE)
         AND b.expiry     = CAST(rc.active_expiry AS DATE)
    ),
    -- Flag roll seams and carry the previous session's date/settle. Kept
    -- separate from the running segment id below because DuckDB won't let a
    -- window aggregate (SUM) wrap another window call (LAG) in one expression.
    flagged AS (
        SELECT
            *,
            CASE WHEN active_expiry <> LAG(active_expiry) OVER w
                 THEN 1 ELSE 0 END AS is_roll,
            LAG(trade_date) OVER w AS prev_date,
            LAG(settle)     OVER w AS prev_active_settle
        FROM active
        WINDOW w AS (PARTITION BY commodity ORDER BY trade_date)
    ),
    seg AS (
        SELECT
            *,
            SUM(is_roll) OVER (PARTITION BY commodity ORDER BY trade_date
                               ROWS UNBOUNDED PRECEDING) AS segment_id
        FROM flagged
    ),
    -- One row per roll seam, carrying old & new contract settles on the last
    -- session before the roll (the overlap day where both still trade).
    gaps AS (
        SELECT
            s.commodity,
            s.segment_id,
            s.prev_active_settle                               AS old_settle,
            bn.settle                                          AS new_settle,
            COALESCE(bn.settle - s.prev_active_settle, 0.0)    AS gap_diff,
            COALESCE(bn.settle / s.prev_active_settle, 1.0)    AS gap_ratio
        FROM seg s
        LEFT JOIN bars bn
          ON bn.commodity  = s.commodity
         AND bn.trade_date = s.prev_date
         AND bn.expiry     = s.active_expiry
        WHERE s.is_roll = 1
    ),
    gap_cum AS (
        SELECT
            commodity, segment_id,
            SUM(gap_diff) OVER (PARTITION BY commodity
                                ORDER BY segment_id
                                ROWS UNBOUNDED PRECEDING)      AS prefix_diff,
            EXP(SUM(LN(gap_ratio)) OVER (PARTITION BY commodity
                                ORDER BY segment_id
                                ROWS UNBOUNDED PRECEDING))     AS prefix_ratio
        FROM gaps
    ),
    totals AS (
        SELECT commodity,
               SUM(gap_diff)            AS total_diff,
               EXP(SUM(LN(gap_ratio)))  AS total_ratio
        FROM gaps GROUP BY commodity
    ),
    all_segments AS (
        SELECT DISTINCT commodity, segment_id FROM seg
    ),
    -- Cumulative adjustment per segment: everything from this seam back to the
    -- start of history. Segment 0 (no roll) and roll-free products fall back to
    -- the identity via COALESCE.
    seg_adj AS (
        SELECT
            a.commodity, a.segment_id,
            COALESCE(t.total_diff, 0.0) - COALESCE(gc.prefix_diff, 0.0)  AS adj_diff,
            COALESCE(t.total_ratio, 1.0) / COALESCE(gc.prefix_ratio, 1.0) AS adj_ratio
        FROM all_segments a
        LEFT JOIN totals  t  ON t.commodity  = a.commodity
        LEFT JOIN gap_cum gc ON gc.commodity = a.commodity
                            AND gc.segment_id = a.segment_id
    )
    SELECT
        s.commodity,
        s.trade_date,
        s.active_expiry              AS expiry,
        s.segment_id,
        {price('open')}   AS open,
        {price('high')}   AS high,
        {price('low')}    AS low,
        {price('close')}  AS close,
        {price('settle')} AS settle,
        s.settle                     AS raw_settle,
        s.volume,
        s.open_interest,
        sa.adj_diff,
        sa.adj_ratio
    FROM seg s
    JOIN seg_adj sa
      ON sa.commodity = s.commodity
     AND sa.segment_id = s.segment_id
    ORDER BY s.commodity, s.trade_date
    """


def continuous_series(store: Store, config: AdjustConfig) -> pd.DataFrame:
    """Return the back-adjusted continuous series for every commodity.

    Requires ``roll_calendar`` to be registered — call
    :func:`cfs.rolls.build_roll_calendar` first.
    """
    return store.sql(_build_query(config.method))
