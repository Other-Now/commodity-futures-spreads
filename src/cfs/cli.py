"""Command-line entry point: ``python -m cfs.cli <command>``.

Commands
--------
generate       write a synthetic bhavcopy CSV
ingest         load bhavcopy CSV(s) into the Parquet lake
continuous     print a back-adjusted continuous series
calendar-spread   front-minus-second spread per commodity
inter-spread   inter-commodity spread (e.g. gold/silver ratio)
validate       run data-quality checks
"""

from __future__ import annotations

import argparse
import sys

import pandas as pd

from cfs import adjust as _adjust
from cfs import rolls as _rolls
from cfs import sample as _sample
from cfs import spreads as _spreads
from cfs import validate as _validate
from cfs.config import AdjustConfig, RollConfig
from cfs.ingest import ingest_csv, ingest_dir
from cfs.store import Store


def _print(df: pd.DataFrame, limit: int | None) -> None:
    pd.set_option("display.max_columns", None)
    pd.set_option("display.width", 200)
    print(df if limit is None else df.head(limit))
    print(f"\n[{len(df)} rows]", file=sys.stderr)


def cmd_generate(a: argparse.Namespace) -> None:
    df = _sample.generate(start=a.start, end=a.end, seed=a.seed)
    df.to_csv(a.out, index=False)
    print(f"wrote {len(df)} rows -> {a.out}", file=sys.stderr)


def cmd_ingest(a: argparse.Namespace) -> None:
    from pathlib import Path

    p = Path(a.path)
    n = ingest_dir(p, a.parquet_root) if p.is_dir() else ingest_csv(p, a.parquet_root)
    print(f"ingested {n} rows -> {a.parquet_root}", file=sys.stderr)


def cmd_continuous(a: argparse.Namespace) -> None:
    store = Store(parquet_root=a.parquet_root)
    roll = RollConfig(method=a.roll, offset_days=a.offset_days, min_oi_ratio=a.min_oi_ratio)
    _rolls.build_roll_calendar(store, roll)
    df = _adjust.continuous_series(store, AdjustConfig(method=a.adjust))
    if a.commodity:
        df = df[df["commodity"] == a.commodity.upper()]
    _print(df, a.limit)


def cmd_calendar_spread(a: argparse.Namespace) -> None:
    store = Store(parquet_root=a.parquet_root)
    df = _spreads.calendar_spread(store)
    if a.commodity:
        df = df[df["commodity"] == a.commodity.upper()]
    _print(df, a.limit)


def cmd_inter_spread(a: argparse.Namespace) -> None:
    store = Store(parquet_root=a.parquet_root)
    df = _spreads.inter_commodity_spread(
        store, a.base, a.quote, method=a.method, multiplier=a.multiplier
    )
    _print(df, a.limit)


def cmd_validate(a: argparse.Namespace) -> None:
    store = Store(parquet_root=a.parquet_root)
    if a.with_rolls:
        _rolls.build_roll_calendar(store, RollConfig(method=a.roll))
    issues = _validate.run_all(store, max_expiry_gap_days=a.max_expiry_gap_days)
    print(_validate.summary(issues).to_string(index=False))
    if a.show:
        _print(issues, a.limit)
    if a.strict and not issues.empty:
        sys.exit(1)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="cfs", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="write a synthetic bhavcopy CSV")
    g.add_argument("--out", default="data/raw/bhavcopy_sample.csv")
    g.add_argument("--start", default="2024-01-01")
    g.add_argument("--end", default="2024-12-31")
    g.add_argument("--seed", type=int, default=7)
    g.set_defaults(func=cmd_generate)

    i = sub.add_parser("ingest", help="load bhavcopy CSV(s) into Parquet")
    i.add_argument("path", help="CSV file or directory of CSVs")
    i.add_argument("--parquet-root", default="data/parquet")
    i.set_defaults(func=cmd_ingest)

    c = sub.add_parser("continuous", help="back-adjusted continuous series")
    c.add_argument("--parquet-root", default="data/parquet")
    c.add_argument("--roll", choices=["calendar", "oi"], default="calendar")
    c.add_argument("--offset-days", type=int, default=5)
    c.add_argument("--min-oi-ratio", type=float, default=1.0)
    c.add_argument("--adjust", choices=["none", "difference", "ratio"], default="difference")
    c.add_argument("--commodity")
    c.add_argument("--limit", type=int, default=20)
    c.set_defaults(func=cmd_continuous)

    cs = sub.add_parser("calendar-spread", help="front-minus-second spread")
    cs.add_argument("--parquet-root", default="data/parquet")
    cs.add_argument("--commodity")
    cs.add_argument("--limit", type=int, default=20)
    cs.set_defaults(func=cmd_calendar_spread)

    isp = sub.add_parser("inter-spread", help="inter-commodity spread")
    isp.add_argument("base")
    isp.add_argument("quote")
    isp.add_argument("--parquet-root", default="data/parquet")
    isp.add_argument("--method", choices=["difference", "ratio"], default="ratio")
    isp.add_argument("--multiplier", type=float, default=1.0)
    isp.add_argument("--limit", type=int, default=20)
    isp.set_defaults(func=cmd_inter_spread)

    v = sub.add_parser("validate", help="run data-quality checks")
    v.add_argument("--parquet-root", default="data/parquet")
    v.add_argument("--with-rolls", action="store_true", help="also check roll monotonicity")
    v.add_argument("--roll", choices=["calendar", "oi"], default="calendar")
    v.add_argument("--max-expiry-gap-days", type=int, default=7)
    v.add_argument("--show", action="store_true", help="print each issue")
    v.add_argument("--strict", action="store_true", help="exit 1 if any issue found")
    v.add_argument("--limit", type=int, default=50)
    v.set_defaults(func=cmd_validate)

    return p


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
