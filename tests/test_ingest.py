"""Ingest + store: schema, partition layout, and column aliasing."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from cfs.ingest import _select_expr, ingest_csv
from cfs.store import Store


def test_partition_layout(parquet_root):
    files = list(Path(parquet_root).rglob("*.parquet"))
    assert files, "no parquet written"
    # hive partitioning by commodity and year
    assert any("commodity=GOLD" in str(f) and "year=2024" in str(f) for f in files)


def test_bars_view_schema(store: Store):
    cols = store.sql("SELECT * FROM bars LIMIT 0").columns.tolist()
    for expected in ["trade_date", "commodity", "expiry", "settle", "open_interest", "days_to_expiry"]:
        assert expected in cols


def test_contracts_are_live_and_ranked(store: Store):
    df = store.sql("SELECT * FROM contracts")
    assert (df["days_to_expiry"] >= 0).all(), "expired contracts leaked into contracts view"
    # front month has rank 1 and the smallest expiry that day
    fronts = df[df["contract_rank"] == 1]
    assert len(fronts) > 0


def test_front_second_pairs(store: Store):
    fs = store.sql("SELECT * FROM front_second")
    assert (fs["front_expiry"] < fs["second_expiry"]).all()


def test_select_expr_aliases_and_missing():
    # canonical names resolve from common spellings; missing settle -> NULL cast
    expr = _select_expr(["Date", "Symbol", "Expiry", "Open", "High", "Low", "Close", "OI"])
    assert "AS trade_date" in expr and "AS commodity" in expr and "AS open_interest" in expr
    assert "CAST(NULL AS DOUBLE) AS settle" in expr


def test_missing_required_column_raises(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("Date,Open,Close\n2024-01-01,1,2\n")  # no commodity/expiry
    with pytest.raises(ValueError, match="missing required"):
        ingest_csv(bad, tmp_path / "pq")
