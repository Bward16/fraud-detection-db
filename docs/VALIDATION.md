# Validation

How this project was validated when it was built, so you (or anyone else)
can independently re-check that the schema, migrations, indexes, and
detection views actually behave as documented. Each check below is a
runnable command plus the output it actually produced against this repo.

## 0. Don't run the smoke tests against your real data

Steps 1-4 use a synthetic sample dataset and are meant to be run against
an **empty** database. If you've already loaded the real Kaggle dataset
(step 5), run the smoke tests against a separate scratch database instead
of `fraud_detection`, so you don't duplicate reference data or risk a
failed insert leaving a half-seeded table:

```bash
docker compose exec db psql -U fraud -d postgres -c "CREATE DATABASE fraud_detection_test;"
export DATABASE_URL="postgresql+psycopg://fraud:fraud@localhost:5432/fraud_detection_test"
alembic upgrade head
# ... run steps 1-4 against this DATABASE_URL ...
docker compose exec db psql -U fraud -d postgres -c "DROP DATABASE fraud_detection_test;"
unset DATABASE_URL
```

## 1. Container and migration state

```bash
docker compose ps
```
```
NAME                 IMAGE         COMMAND                  SERVICE   STATUS
fraud_detection_db   postgres:16   "docker-entrypoint.s…"   db        Up (healthy)
```

```bash
alembic current
```
```
c34f4b0452dc (head)
```

Confirms both migrations (`initial schema`, `detection views`) are applied
and the container passed its `pg_isready` healthcheck.

## 2. Schema landed correctly

```bash
docker compose exec db psql -U fraud -d fraud_detection -c "\dt" -c "\di"
```

Expected: 8 tables (`customers`, `accounts`, `cards`, `merchants`,
`merchant_categories`, `transactions`, `transaction_features`,
`alembic_version`) and 16 indexes, including the three purpose-built ones
on `transactions` (`ix_transactions_card_id_occurred_at`,
`ix_transactions_merchant_id_occurred_at`,
`ix_transactions_occurred_at`) — see `README.md`'s indexing table for what
each backs.

## 3. Indexes are actually used, not just present

Having an index doesn't mean the planner uses it. Verify directly:

```bash
docker compose exec db psql -U fraud -d fraud_detection -c \
  "EXPLAIN ANALYZE SELECT * FROM transactions
   WHERE card_id = (SELECT card_id FROM transactions LIMIT 1)
   ORDER BY occurred_at;"
```

Observed plan:
```
Bitmap Heap Scan on transactions
  Recheck Cond: (card_id = $0)
  ->  Bitmap Index Scan on ix_transactions_card_id_occurred_at
        Index Cond: (card_id = $0)
Execution Time: 0.109 ms
```

The `Bitmap Index Scan on ix_transactions_card_id_occurred_at` line is the
thing to check for — without the composite index this would fall back to
a `Seq Scan` on `transactions`.

## 4. End-to-end pipeline smoke test (synthetic data)

Generates a small CSV with the same columns as the real Kaggle dataset
(`Time`, `V1`-`V28`, `Amount`, `Class`), so the loader can be exercised
without needing Kaggle credentials:

```bash
python scripts/generate_sample_data.py --rows 500
python scripts/load_data.py --csv data/raw/sample_creditcard.csv \
  --customers 50 --merchants 20 --batch-size 200
```
```
Seeding 50 customers and 20 merchants...
Loading transactions from data/raw/sample_creditcard.csv...
  loaded 200 transactions...
  loaded 400 transactions...
  loaded 500 transactions...
Done.
```

Then check referential integrity held and row counts line up
(`customers` * ~2.25 ≈ `cards`, `transactions` == CSV row count):

```bash
docker compose exec db psql -U fraud -d fraud_detection_test \
  -c "select count(*) from customers;" \
  -c "select count(*) from cards;" \
  -c "select count(*) from merchants;" \
  -c "select count(*), sum(is_fraud::int) from transactions;" \
  -c "select count(*) from transaction_features;"
```

Observed (with `--rows 500`, `--customers 50 --merchants 20`):
```
customers: 50
cards: 113
merchants: 20
transactions: 500, fraud_count: 13
transaction_features: 500
```
`transaction_features` count equals `transactions` count confirms the 1:1
relationship held for every row (no orphaned or missing feature rows).

## 5. Detection views produce sane output

Against the same smoke-test data:

```bash
docker compose exec db psql -U fraud -d fraud_detection_test \
  -c "select * from v_flagged_transactions limit 5;" \
  -c "select * from v_daily_fraud_rate_by_category limit 5;"
```

Check for, specifically:
- `amount_zscore` is `NULL` for each card's **first two** transactions when its opening timestamps are distinct. Tied opening timestamps can change the number of rows without enough history. This is expected, not a bug, and it has two distinct
  causes:
  - the first transaction has no earlier history at all, so
    `trailing_avg_amount` is `NULL` — the leakage-safe behaviour
    `RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW EXCLUDE GROUP` is
    supposed to produce;
  - the second has a one-row baseline, and `stddev_samp` of a single value
    is `NULL` by definition, so there is no spread to measure against.

  On the previously measured dataset (whose opening timestamps were distinct), that was 4,480 + 4,480 `NULL`s for 4,480 cards, plus
  29 more where a card's whole trailing history has the same amount
  (`trailing_stddev_amount = 0`), giving 8,989 in total. If you see a
  different split, something has changed:

  ```bash
  docker compose exec db psql -U fraud -d fraud_detection -c "
  SELECT
    count(*) FILTER (WHERE trailing_avg_amount IS NULL) AS no_history_at_all,
    count(*) FILTER (WHERE trailing_avg_amount IS NOT NULL
                       AND trailing_stddev_amount IS NULL) AS single_row_baseline,
    count(*) FILTER (WHERE trailing_stddev_amount = 0) AS zero_variance_baseline
  FROM v_amount_anomalies;"
  ```
- A card's transactions that share an `occurred_at` value all get the same
  baseline. This is covered automatically by
  `tests/test_amount_baseline_window.py`; run `pytest` rather than checking
  it by hand.
- `txn_count_trailing_1h` is always `>= 1` (a transaction always counts
  itself) and only increases for transactions close together in time for
  the *same* card.
- `v_daily_fraud_rate_by_category` rows sum to the same total transaction
  count as `select count(*) from transactions` when grouped back up.

## 6. Full real-dataset validation

After `python scripts/download_dataset.py && python scripts/load_data.py`
against the actual Kaggle CSV (284,807 rows):

```bash
docker compose exec db psql -U fraud -d fraud_detection \
  -c "select count(*) as customers from customers;" \
  -c "select count(*) as cards from cards;" \
  -c "select count(*) transactions, sum(is_fraud::int) fraud_count,
      round(100.0*sum(is_fraud::int)/count(*),4) fraud_pct from transactions;" \
  -c "select count(*) as features from transaction_features;"
```

Observed:
```
customers: 2000    cards: 4480    merchants: 300
transactions: 284807, fraud_count: 492, fraud_pct: 0.1727
features: 284807
```

**The cross-check that matters**: 284,807 rows and 492 fraud cases
(0.1727%) is the published shape of the ULB dataset itself — if your
counts don't match this, the download or load step silently
dropped/duplicated rows and should be re-run from a truncated table
(see `README.md`'s reload instructions).

Then re-run the query-plan check from step 3 and the view-correctness
spot checks from step 5 against `fraud_detection` (not
`fraud_detection_test`) to confirm they still hold at full volume, and
time the aggregate views:

```bash
docker compose exec db psql -U fraud -d fraud_detection \
  -c "\timing on" \
  -c "select count(*) from v_flagged_transactions;"
```

Observed: `40562` rows in ~2.2s over the full 284,807-row table — flags
~14% of transactions but only catches 86 of the 492 real fraud cases.
That's expected, not a bug: card/merchant assignment in `load_data.py` is
uniform-random rather than based on real spending history, and the
detection thresholds are illustrative (see `README.md`'s "Known open
items"). This number is a baseline to compare future threshold tuning
against, not a target you should expect the current rules to hit.
