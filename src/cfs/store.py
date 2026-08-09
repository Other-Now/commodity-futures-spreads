"""The DuckDB store: a thin wrapper that points DuckDB at the Parquet lake
and installs the derived views.

The philosophy here is *SQL-first*. ``Store`` owns a DuckDB connection and
exposes it; all the domain logic lives in SQL (see ``sql/views.sql`` and the
query builders in ``cfs.rolls`` / ``cfs.adjust``). Python only orchestrates.
"""

from __future__ import annotations

from importlib import resources
from pathlib import Path
from typing import Optional

import duckdb
import pandas as pd

DEFAULT_PARQUET_ROOT = Path("data/parquet")


class Store:
    """Owns a DuckDB connection wired to the Parquet lake.

    Parameters
    ----------
    parquet_root:
        Directory holding the hive-partitioned Parquet files
        (``commodity=.../year=.../*.parquet``). It need not exist yet — an
        empty lake simply yields empty views until :mod:`cfs.ingest` writes
        into it.
    db_path:
        DuckDB database file, or ``":memory:"`` (default) for an ephemeral
        analytical session — the Parquet files are the durable store.
    """

    def __init__(
        self,
        parquet_root: str | Path = DEFAULT_PARQUET_ROOT,
        db_path: str = ":memory:",
    ) -> None:
        self.parquet_root = Path(parquet_root)
        self.db_path = db_path
        self.con = duckdb.connect(db_path)
        self.refresh_views()

    # -- lifecycle ---------------------------------------------------------
    def refresh_views(self) -> None:
        """(Re)create ``raw_bars`` over the current Parquet files and reload
        every derived view. Call after an ingest so new partitions are seen."""
        glob = str(self.parquet_root / "**" / "*.parquet")
        has_data = any(self.parquet_root.rglob("*.parquet"))
        if has_data:
            self.con.execute(
                f"""
                CREATE OR REPLACE VIEW raw_bars AS
                SELECT * FROM read_parquet(
                    '{glob}',
                    hive_partitioning = true,
                    union_by_name = true
                )
                """
            )
        else:
            # An empty lake still needs a raw_bars with the right shape so the
            # derived views compile and return zero rows.
            self.con.execute(
                """
                CREATE OR REPLACE VIEW raw_bars AS
                SELECT
                    CAST(NULL AS DATE)    AS trade_date,
                    CAST(NULL AS VARCHAR) AS commodity,
                    CAST(NULL AS DATE)    AS expiry,
                    CAST(NULL AS DOUBLE)  AS open,
                    CAST(NULL AS DOUBLE)  AS high,
                    CAST(NULL AS DOUBLE)  AS low,
                    CAST(NULL AS DOUBLE)  AS close,
                    CAST(NULL AS DOUBLE)  AS settle,
                    CAST(NULL AS BIGINT)  AS volume,
                    CAST(NULL AS BIGINT)  AS open_interest
                WHERE FALSE
                """
            )
        self._load_sql("views.sql")

    def _load_sql(self, name: str) -> None:
        sql = resources.files("cfs.sql").joinpath(name).read_text()
        self.con.execute(sql)

    # -- query helpers -----------------------------------------------------
    def sql(self, query: str, params: Optional[list] = None) -> pd.DataFrame:
        """Run a query and return a pandas DataFrame."""
        return self.con.execute(query, params or []).df()

    def register(self, name: str, df: pd.DataFrame) -> None:
        """Expose a DataFrame as a DuckDB view (used to feed the roll
        calendar computed in Python back into the SQL layer)."""
        self.con.register(name, df)

    def commodities(self) -> list[str]:
        rows = self.sql(
            "SELECT DISTINCT commodity FROM bars ORDER BY commodity"
        )
        return rows["commodity"].tolist()

    def close(self) -> None:
        self.con.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
