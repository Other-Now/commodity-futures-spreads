"""Ingest exchange bhavcopy CSVs into the partitioned Parquet lake.

The canonical schema every downstream view expects is:

    trade_date DATE, commodity VARCHAR, expiry DATE,
    open/high/low/close/settle DOUBLE, volume BIGINT, open_interest BIGINT

MCX daily bhavcopy ships contract-wise with expiry and OI, so it maps
directly. :data:`COLUMN_ALIASES` covers the common header spellings; extend it
if you point this at a different exchange feed.
"""

from __future__ import annotations

from pathlib import Path

import duckdb

# Maps a *lower-cased, stripped* source header -> canonical column name.
COLUMN_ALIASES: dict[str, str] = {
    "date": "trade_date",
    "trade_date": "trade_date",
    "timestamp": "trade_date",
    "symbol": "commodity",
    "commodity": "commodity",
    "underlying": "commodity",
    "expiry": "expiry",
    "expiry_date": "expiry",
    "expiry_dt": "expiry",
    "open": "open",
    "open_price": "open",
    "high": "high",
    "high_price": "high",
    "low": "low",
    "low_price": "low",
    "close": "close",
    "close_price": "close",
    "settle": "settle",
    "settle_price": "settle",
    "settlement_price": "settle",
    "volume": "volume",
    "traded_qty": "volume",
    "contracts_traded": "volume",
    "open_interest": "open_interest",
    "oi": "open_interest",
    "open_int": "open_interest",
}

CANONICAL_COLUMNS = [
    "trade_date",
    "commodity",
    "expiry",
    "open",
    "high",
    "low",
    "close",
    "settle",
    "volume",
    "open_interest",
]


def _select_expr(source_cols: list[str]) -> str:
    """Build the SELECT list that renames source headers to canonical names
    and supplies NULLs for anything missing (e.g. a feed without `settle`)."""
    norm = {c.strip().lower(): c for c in source_cols}
    present: dict[str, str] = {}
    for raw_lower, raw in norm.items():
        canon = COLUMN_ALIASES.get(raw_lower)
        if canon and canon not in present:
            present[canon] = raw

    missing = {"trade_date", "commodity", "expiry", "close"} - present.keys()
    if missing:
        raise ValueError(
            f"bhavcopy is missing required column(s): {sorted(missing)}; "
            f"saw headers {source_cols}"
        )

    pieces = []
    for canon in CANONICAL_COLUMNS:
        if canon in present:
            pieces.append(f'"{present[canon]}" AS {canon}')
        else:
            pieces.append(f"CAST(NULL AS DOUBLE) AS {canon}")
    return ", ".join(pieces)


def ingest_csv(
    csv_path: str | Path,
    parquet_root: str | Path = "data/parquet",
    con: duckdb.DuckDBPyConnection | None = None,
) -> int:
    """Read one bhavcopy CSV and append it to the Parquet lake, partitioned by
    ``commodity`` and ``year``. Returns the number of rows written.

    Partitioning by commodity keeps per-product scans cheap; the nested year
    keeps each partition file to a sane size for daily bars.
    """
    csv_path = Path(csv_path)
    parquet_root = Path(parquet_root)
    parquet_root.mkdir(parents=True, exist_ok=True)
    owns = con is None
    con = con or duckdb.connect()
    try:
        cols = con.execute(
            f"SELECT * FROM read_csv_auto('{csv_path}') LIMIT 0"
        ).df().columns.tolist()
        select_expr = _select_expr(cols)

        con.execute(
            f"""
            COPY (
                SELECT
                    CAST(trade_date AS DATE)      AS trade_date,
                    UPPER(TRIM(commodity))        AS commodity,
                    CAST(expiry AS DATE)          AS expiry,
                    CAST(open AS DOUBLE)          AS open,
                    CAST(high AS DOUBLE)          AS high,
                    CAST(low AS DOUBLE)           AS low,
                    CAST(close AS DOUBLE)         AS close,
                    CAST(settle AS DOUBLE)        AS settle,
                    CAST(volume AS BIGINT)        AS volume,
                    CAST(open_interest AS BIGINT) AS open_interest,
                    year(CAST(trade_date AS DATE)) AS year
                FROM (SELECT {select_expr} FROM read_csv_auto('{csv_path}'))
            )
            TO '{parquet_root}'
            (FORMAT PARQUET, PARTITION_BY (commodity, year),
             OVERWRITE_OR_IGNORE, FILENAME_PATTERN 'part_{{uuid}}')
            """
        )
        n = con.execute(
            f"SELECT COUNT(*) FROM read_csv_auto('{csv_path}')"
        ).fetchone()[0]
        return int(n)
    finally:
        if owns:
            con.close()


def ingest_dir(
    csv_dir: str | Path,
    parquet_root: str | Path = "data/parquet",
    pattern: str = "*.csv",
) -> int:
    """Ingest every CSV under ``csv_dir`` matching ``pattern``."""
    csv_dir = Path(csv_dir)
    con = duckdb.connect()
    total = 0
    try:
        for csv in sorted(csv_dir.glob(pattern)):
            total += ingest_csv(csv, parquet_root, con=con)
    finally:
        con.close()
    return total
