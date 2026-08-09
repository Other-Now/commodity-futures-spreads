# commodity-futures-spreads

A small **DuckDB + Parquet** store for exchange-traded commodity futures that
turns a pile of contract-wise daily bars into the three things a commodity
researcher actually asks for:

1. a **continuous contract** — one price history spanning many expiring
   contracts, with the roll artefacts removed;
2. **spreads** — calendar (front vs. deferred) and inter-commodity (e.g. the
   gold/silver ratio);
3. a **data-quality report** you can gate CI on.

It is **SQL-first**: the domain model lives in views and window-function
queries you can read (`src/cfs/sql/`, `src/cfs/adjust.py`, `src/cfs/spreads.py`),
and Python only orchestrates. Data is **daily bar** data (bhavcopy), not tick.

The bundled generator produces a realistic **MCX-style** feed (contract chain
with expiry and open interest) so everything runs with zero external downloads;
point the ingester at real bhavcopy CSVs and nothing downstream changes.

---

## Install

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"      # or: pip install -r requirements.txt
```

## 60-second quickstart

```bash
# 1. generate a synthetic bhavcopy and land it in the Parquet lake
python scripts/generate_sample.py --out data/raw/bhavcopy_sample.csv
python -m cfs.cli ingest data/raw/bhavcopy_sample.csv

# 2. a back-adjusted continuous series (open-interest roll, ratio-adjusted)
python -m cfs.cli continuous --roll oi --adjust ratio --commodity GOLD

# 3. spreads
python -m cfs.cli calendar-spread --commodity GOLD
python -m cfs.cli inter-spread GOLD SILVER --method ratio

# 4. data-quality gate
python -m cfs.cli validate --with-rolls --roll oi --strict
```

---

## The one query most people want

Give me the front contract each day, rolled on **open-interest crossover**, and
**difference back-adjusted** so price changes are continuous. In Python:

```python
from cfs import api
from cfs.config import RollConfig, AdjustConfig

store = api.open_store("data/parquet")
df = api.continuous(
    store,
    roll=RollConfig(method="oi", min_oi_ratio=1.0),
    adjust=AdjustConfig(method="difference"),
)
df[df.commodity == "GOLD"][["trade_date", "expiry", "settle", "raw_settle", "adj_diff"]]
```

Under the hood that is one DuckDB query (`cfs.adjust._build_query`) over these
views, which you can query directly:

| view | grain | what it gives you |
|------|-------|-------------------|
| `bars` | contract × session | canonical OHLC/settle/OI + `days_to_expiry` |
| `contracts` | live contract × session | `contract_rank` (1 = front month) |
| `front_second` | commodity × session | front and second month side by side |
| `roll_calendar` | commodity × session | the active contract (registered by `cfs.rolls`) |

```sql
-- e.g. the front-month settle curve straight from SQL
SELECT commodity, trade_date, settle, open_interest
FROM contracts WHERE contract_rank = 1 ORDER BY commodity, trade_date;
```

---

## The concepts, and the choices this repo exposes

### Rolls — *when* to switch to the next contract
Futures expire, so a continuous series has to hop from one contract to the next.
Configured via `RollConfig`:

- **`calendar`** — roll when the front has `offset_days` or fewer days to
  expiry. Predictable and reproducible.
- **`oi`** — roll the day the second month's open interest overtakes the
  front's (`min_oi_ratio` adds a buffer to avoid whipsaws). This tracks where
  liquidity actually is; on the sample data it rolls ~2 weeks before the
  calendar rule. Parsing OI out of the exchange feed is what makes this rule
  possible — it's an MCX MDI field.

Both rules are **monotonic**: the series never rolls back to an earlier expiry.

### Adjustment — *how* to hide the price gap at the roll
At a roll the two contracts trade at different prices; stitching them naively
invents a jump. Configured via `AdjustConfig`:

- **`difference`** (Panama / back-adjustment) — subtract the cumulative seam gap
  from all prior history. Keeps absolute **price changes** honest. Use for
  spreads and any additive analysis. The most recent segment keeps raw prices;
  older bars are shifted (so historical *levels* can go negative in deep
  back-adjusted series — that's expected).
- **`ratio`** — scale prior history by the cumulative seam ratio. Keeps
  percentage **returns** honest. Use for return/vol work.
- **`none`** — raw active contract, visible jumps at each roll.

*Why it's correct:* at every seam, the step in the additive adjustment exactly
equals the two contracts' price gap on the overlap day — which is what makes the
stitched series continuous. That invariant is asserted in
`tests/test_adjust.py::test_difference_seam_step_equals_contract_gap`.

### Spreads
- **Calendar** — `front_settle - second_settle` per commodity. Positive =
  backwardation, negative = contango.
- **Inter-commodity** — `base/quote` (ratio, e.g. gold/silver) or
  `base - multiplier*quote` (difference). See `cfs.spreads`.

---

## Using real MCX data

MCX publishes a free daily bhavcopy, contract-wise, carrying expiry and open
interest. Save the CSVs and:

```bash
python -m cfs.cli ingest /path/to/bhavcopy_dir      # a file or a directory
```

The ingester maps common header spellings to the canonical schema (see
`COLUMN_ALIASES` in `src/cfs/ingest.py`); add an alias if your feed differs.
Data lands as hive-partitioned Parquet — `commodity=<X>/year=<YYYY>/` — so
per-product scans stay cheap. **Note:** real bhavcopy dates may not be ISO
(`DD-MMM-YYYY` etc.); adjust the `CAST(... AS DATE)` / add a `strptime` in
`ingest.py` for your feed's format.

## Data quality

`cfs.validate` runs five checks — `duplicate_row`, `price_sanity`,
`session_gap`, `expiry_coverage`, and (when a roll calendar is registered)
`roll_backward` — and returns one tidy issues table. `--strict` exits non-zero,
which is how CI gates ingestion. Without an exchange **holiday calendar**,
`session_gap` also flags holidays; pass known holidays to suppress them
(`run_all(store, holidays=[...])`).

## Layout

```
src/cfs/
  store.py      DuckDB connection + Parquet wiring + view loading
  sql/views.sql bars / contracts / front_second
  ingest.py     bhavcopy CSV -> partitioned Parquet
  sample.py     synthetic MCX-style bhavcopy generator
  rolls.py      roll calendar (calendar + OI-crossover state machine)
  adjust.py     back-adjusted continuous series (one window-function query)
  spreads.py    calendar + inter-commodity spreads
  validate.py   data-quality checks
  api.py / cli.py  convenience wrappers
tests/          pytest suite (roll monotonicity, Panama invariant, spreads, QC)
.github/workflows/ci.yml
```

## Scope / honesty

- **Daily bars, not tick.** This is a research data store, not an execution or
  microstructure tool.
- **No backtester.** Continuous series and spreads are inputs to research; a
  strategy engine is deliberately out of scope.
- The synthetic feed is a faithful *shape* (carry along the curve, OI migrating
  to the next month), not real prices — swap in real bhavcopy for real numbers.
