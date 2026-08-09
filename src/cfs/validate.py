"""Data-quality validation.

A researcher trusts a continuous series only as far as they trust the bars under
it, so every check here answers a question you'd ask before using the data:

* **duplicate_row** — the same (commodity, session, contract) more than once.
* **price_sanity** — high<low, crossed OHLC, or non-positive settle.
* **session_gap** — a business day with no session for a commodity. Without an
  exchange holiday calendar this also surfaces holidays; that's expected — pass
  ``holidays=`` to suppress known ones.
* **expiry_coverage** — a contract whose last bar is well before its expiry
  (data went missing before the contract died).
* **roll_backward** — the roll calendar stepped to an *earlier* expiry (only run
  when ``roll_calendar`` is registered).

Each check yields uniform columns ``(check, commodity, ref, detail)`` so results
concatenate into one issues table.
"""

from __future__ import annotations

from typing import Iterable, Optional

import pandas as pd

from cfs.store import Store

_DUPLICATES = """
SELECT 'duplicate_row' AS check, commodity, CAST(trade_date AS VARCHAR) AS ref,
       'expiry=' || CAST(expiry AS VARCHAR) || ' occurs ' || CAST(COUNT(*) AS VARCHAR) || 'x' AS detail
FROM bars
GROUP BY commodity, trade_date, expiry
HAVING COUNT(*) > 1
"""

_PRICE_SANITY = """
SELECT 'price_sanity' AS check, commodity, CAST(trade_date AS VARCHAR) AS ref,
       'expiry=' || CAST(expiry AS VARCHAR) || ' crossed/invalid OHLC' AS detail
FROM bars
WHERE high < low OR high < close OR low > close
   OR high < open OR low > open OR settle <= 0
"""

_SESSION_GAPS = """
WITH sess AS (SELECT DISTINCT commodity, trade_date FROM bars),
bounds AS (SELECT commodity, min(trade_date) AS lo, max(trade_date) AS hi
           FROM sess GROUP BY commodity),
cal AS (
    SELECT b.commodity, CAST(g.d AS DATE) AS trade_date
    FROM bounds b,
         generate_series(b.lo, b.hi, INTERVAL 1 DAY) AS g(d)
    WHERE dayofweek(CAST(g.d AS DATE)) NOT IN (0, 6)   -- drop Sun(0)/Sat(6)
)
SELECT 'session_gap' AS check, cal.commodity,
       CAST(cal.trade_date AS VARCHAR) AS ref,
       'no session on this business day' AS detail
FROM cal
LEFT JOIN sess s
       ON s.commodity = cal.commodity AND s.trade_date = cal.trade_date
WHERE s.trade_date IS NULL
ORDER BY cal.commodity, cal.trade_date
"""

_EXPIRY_COVERAGE = """
WITH data_end AS (
    SELECT commodity, max(trade_date) AS last_session
    FROM bars GROUP BY commodity
),
contract AS (
    SELECT commodity, expiry, max(trade_date) AS last_bar
    FROM bars GROUP BY commodity, expiry
)
SELECT 'expiry_coverage' AS check, c.commodity, CAST(c.expiry AS VARCHAR) AS ref,
       'last bar ' || CAST(c.last_bar AS VARCHAR) || ' is '
         || CAST(date_diff('day', c.last_bar, c.expiry) AS VARCHAR)
         || 'd before expiry' AS detail
FROM contract c
JOIN data_end d ON d.commodity = c.commodity
-- Only contracts that expired inside the data window: a contract expiring after
-- the last session is simply truncated by the window, not a coverage gap.
WHERE c.expiry <= d.last_session
  AND date_diff('day', c.last_bar, c.expiry) > ?
ORDER BY c.commodity, c.expiry
"""

_ROLL_BACKWARD = """
WITH c AS (
    SELECT commodity, trade_date, CAST(active_expiry AS DATE) AS active_expiry,
           LAG(CAST(active_expiry AS DATE)) OVER (
               PARTITION BY commodity ORDER BY trade_date) AS prev
    FROM roll_calendar
)
SELECT 'roll_backward' AS check, commodity, CAST(trade_date AS VARCHAR) AS ref,
       'rolled back ' || CAST(prev AS VARCHAR) || ' -> '
         || CAST(active_expiry AS VARCHAR) AS detail
FROM c
WHERE prev IS NOT NULL AND active_expiry < prev
"""

_COLUMNS = ["check", "commodity", "ref", "detail"]


def _has_view(store: Store, name: str) -> bool:
    q = "SELECT 1 FROM duckdb_views() WHERE view_name = ? LIMIT 1"
    return not store.sql(q, [name]).empty


def run_all(
    store: Store,
    max_expiry_gap_days: int = 7,
    holidays: Optional[Iterable[str]] = None,
) -> pd.DataFrame:
    """Run every check and return one tidy issues DataFrame."""
    frames = [
        store.sql(_DUPLICATES),
        store.sql(_PRICE_SANITY),
        store.sql(_SESSION_GAPS),
        store.sql(_EXPIRY_COVERAGE, [max_expiry_gap_days]),
    ]
    if _has_view(store, "roll_calendar"):
        frames.append(store.sql(_ROLL_BACKWARD))

    issues = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=_COLUMNS)

    if holidays:
        holi = {pd.Timestamp(h).date().isoformat() for h in holidays}
        keep = ~((issues["check"] == "session_gap") & issues["ref"].isin(holi))
        issues = issues[keep].reset_index(drop=True)

    return issues[_COLUMNS]


def summary(issues: pd.DataFrame) -> pd.DataFrame:
    """Count issues per check — the one line you'd print in CI."""
    if issues.empty:
        return pd.DataFrame({"check": [], "n": []})
    return (
        issues.groupby("check").size().reset_index(name="n").sort_values("n", ascending=False)
    )
