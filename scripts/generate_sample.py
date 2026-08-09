#!/usr/bin/env python3
"""Write a synthetic MCX-style bhavcopy CSV to data/raw/.

Usage:
    python scripts/generate_sample.py [--out PATH] [--start DATE] [--end DATE]
"""
from __future__ import annotations

import argparse
from pathlib import Path

from cfs import sample


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="data/raw/bhavcopy_sample.csv")
    ap.add_argument("--start", default="2024-01-01")
    ap.add_argument("--end", default="2024-12-31")
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    df = sample.generate(start=args.start, end=args.end, seed=args.seed)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False)
    print(f"wrote {len(df)} rows across {df['commodity'].nunique()} commodities -> {out}")


if __name__ == "__main__":
    main()
