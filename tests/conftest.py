"""Shared fixtures: a Parquet lake and Store built from synthetic bhavcopy."""

from __future__ import annotations

import pytest

from cfs import sample
from cfs.ingest import ingest_csv
from cfs.store import Store


@pytest.fixture(scope="session")
def parquet_root(tmp_path_factory) -> str:
    """Generate one synthetic bhavcopy, ingest it, return the Parquet root."""
    root = tmp_path_factory.mktemp("lake") / "parquet"
    csv = tmp_path_factory.mktemp("raw") / "bhavcopy.csv"
    sample.generate(start="2024-01-01", end="2024-12-31", seed=7).to_csv(csv, index=False)
    n = ingest_csv(csv, root)
    assert n > 0
    return str(root)


@pytest.fixture()
def store(parquet_root) -> Store:
    s = Store(parquet_root=parquet_root)
    yield s
    s.close()
