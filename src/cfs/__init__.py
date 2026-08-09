"""cfs — commodity-futures-spreads.

A DuckDB/Parquet store for exchange-traded commodity futures with
configurable roll rules, back-adjusted continuous series, and spread
construction. The public surface is intentionally small and SQL-first;
see ``cfs.api`` for the convenience wrappers a researcher would call.
"""

from cfs.config import RollConfig, AdjustConfig
from cfs.store import Store

__all__ = ["Store", "RollConfig", "AdjustConfig"]
__version__ = "0.1.0"
