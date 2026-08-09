"""High-level convenience API.

Everything here is a thin composition of the SQL-first building blocks; reach
for the modules directly (``cfs.rolls``, ``cfs.adjust``, ``cfs.spreads``) when
you want the intermediate tables.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from cfs import adjust as _adjust
from cfs import rolls as _rolls
from cfs.config import AdjustConfig, RollConfig
from cfs.store import Store


def open_store(
    parquet_root: str | Path = "data/parquet", db_path: str = ":memory:"
) -> Store:
    """Open a :class:`~cfs.store.Store` over the Parquet lake."""
    return Store(parquet_root=parquet_root, db_path=db_path)


def continuous(
    store: Store,
    roll: RollConfig | None = None,
    adjust: AdjustConfig | None = None,
) -> pd.DataFrame:
    """Build a back-adjusted continuous series end to end.

    Builds the roll calendar under ``roll`` (registering ``roll_calendar``),
    then the adjusted series under ``adjust``. Returns one row per session per
    commodity with adjusted OHLC/settle, the raw settle, and the adjustment.
    """
    roll = roll or RollConfig()
    adjust = adjust or AdjustConfig()
    _rolls.build_roll_calendar(store, roll)
    return _adjust.continuous_series(store, adjust)
