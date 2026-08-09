-- Derived views over the raw partitioned Parquet store.
--
-- `raw_bars` is created by cfs.store at connection time and points at the
-- hive-partitioned Parquet files (commodity=.../year=...). Everything below is
-- pure SQL so a researcher can read the whole model without touching Python.

-- One row per (commodity, contract, session). `settle` is the row used for all
-- downstream pricing; on MCX-style data it is the settlement price and falls
-- back to close when settlement is absent.
CREATE OR REPLACE VIEW bars AS
SELECT
    trade_date,
    commodity,
    expiry,
    open,
    high,
    low,
    close,
    COALESCE(settle, close)                       AS settle,
    volume,
    open_interest,
    date_diff('day', trade_date, expiry)          AS days_to_expiry
FROM raw_bars;

-- Live contracts only (not yet expired), ranked front-first per session.
-- contract_rank = 1 is the front month, 2 the second month, and so on.
CREATE OR REPLACE VIEW contracts AS
SELECT
    *,
    ROW_NUMBER() OVER (
        PARTITION BY commodity, trade_date
        ORDER BY expiry
    ) AS contract_rank
FROM bars
WHERE days_to_expiry >= 0;

-- Convenience view: the front and second month side by side per session, which
-- is what both the OI-crossover roll rule and calendar spreads are built on.
CREATE OR REPLACE VIEW front_second AS
SELECT
    f.commodity,
    f.trade_date,
    f.expiry                AS front_expiry,
    f.settle                AS front_settle,
    f.open_interest         AS front_oi,
    f.days_to_expiry        AS front_dte,
    s.expiry                AS second_expiry,
    s.settle                AS second_settle,
    s.open_interest         AS second_oi
FROM contracts f
LEFT JOIN contracts s
       ON s.commodity = f.commodity
      AND s.trade_date = f.trade_date
      AND s.contract_rank = 2
WHERE f.contract_rank = 1;
