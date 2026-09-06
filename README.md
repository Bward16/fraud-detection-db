# Fraud Detection DB

A normalized relational database for a card-transaction fraud-detection
system, built on top of the [ULB Credit Card Fraud dataset](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud)
(285K real, labeled European card transactions, ~0.17% fraud).

**This is a database engineering project, not an ML project.** The Kaggle
data is used purely as a real, labeled transactions fact table. The
interesting part is everything around it: relationalizing a flat research
CSV into a realistic multi-table schema, indexing it for the query patterns
a fraud system actually runs, and expressing rule-based fraud detection as
SQL (views/window functions), not a classifier.

## Learning goals

1. **Schema design** — model a multi-table financial system (customers,
   accounts, cards, merchants, transactions) from a flat dataset, with
   proper normalization, foreign keys, and constraints.
2. **Query performance** — write and tune the queries a real fraud system
   needs (velocity checks, time-window aggregations), and be able to
   explain the indexing decisions behind them (see `EXPLAIN ANALYZE`
   below).
3. **SQL-based detection logic** — push fraud-flagging rules into the
   database layer as views/window functions, rather than application code
   or an ML model.

## Schema

```
customers ──< accounts ──< cards ──< transactions >── merchants ──> merchant_categories
                                          │
                                          └──1:1── transaction_features (V1-V28, anonymized)
```

- **customers / accounts / cards** — synthesized (via Faker), since the
  source dataset has no identity data. Models the realistic hierarchy of a
  card system: a customer can hold multiple accounts, each account can
  issue multiple cards.
- **merchants / merchant_categories** — synthesized, with realistic MCC
  (merchant category codes).
- **transactions** — the fact table. `card_id` and `merchant_id` are
  synthesized assignments; `amount`, `occurred_at` (derived from the
  dataset's `Time` offset), and `is_fraud` (from `Class`) are real.
- **transaction_features** — the anonymized `V1`-`V28` PCA columns from the
  source dataset, split into their own 1:1 table. These aren't
  human-interpretable and aren't touched by the business/detection
  queries below, so keeping them off the hot `transactions` table keeps
  it narrow.

See `app/models.py` for the SQLAlchemy models and `alembic/versions/` for
the migrations that created this schema.

## Indexing strategy

| Index | Backs |
|---|---|
| `ix_transactions_card_id_occurred_at` | Per-card rolling-window queries (velocity checks, amount anomaly baselines) — the query pattern in `sql/detection_views.sql` |
| `ix_transactions_merchant_id_occurred_at` | Per-merchant time-window aggregations |
| `ix_transactions_occurred_at` | Global time-range queries (e.g. daily fraud-rate reporting) |
| `ix_accounts_customer_id`, `ix_cards_account_id`, `ix_merchants_category_id` | FK lookups — Postgres does **not** auto-index foreign key columns (only primary keys), so these are added explicitly |

Confirm the composite index is actually being used for a per-card lookup:

```sql
EXPLAIN ANALYZE
SELECT * FROM transactions
WHERE card_id = '<some-uuid>'
ORDER BY occurred_at;
-- -> Bitmap Index Scan on ix_transactions_card_id_occurred_at
```

## SQL-based detection logic

`sql/detection_views.sql` (applied via the `detection views` Alembic
migration) implements rule-based fraud signals as views, using window
functions:

- **`v_card_velocity`** — rolling count/sum of a card's transactions in
  the trailing 1 hour, via `RANGE BETWEEN INTERVAL '1 hour' PRECEDING AND
  CURRENT ROW` (a true time-based window, not row-count based).
- **`v_amount_anomalies`** — each transaction's amount as a z-score
  against that card's own trailing average/stddev, via `RANGE BETWEEN
  UNBOUNDED PRECEDING AND CURRENT ROW EXCLUDE GROUP` — the baseline covers
  only strictly earlier timestamps, so a transaction can't inflate its own
  baseline (leakage-safe). `EXCLUDE GROUP` rather than `ROWS ... AND 1
  PRECEDING` because a positional frame gives tied `occurred_at` rows
  different baselines depending on an order the query never defines; a
  value-based frame treats tied rows as one peer group and excludes all of
  them. See `tests/test_amount_baseline_window.py`.
- **`v_flagged_transactions`** — combines both into a single rule: flag if
  `txn_count_trailing_1h >= 5` (card-testing pattern) or `amount_zscore >
  3` (statistical outlier for that card).
- **`v_daily_fraud_rate_by_category`** — daily fraud rate per merchant
  category, the kind of aggregate a fraud-ops dashboard would run.

## Setup

Requires Docker and Python 3.10+.

```bash
docker compose up -d              # starts Postgres on localhost:5432
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env              # adjust DATABASE_URL if needed
alembic upgrade head              # creates tables + detection views
```

## Loading data

The dataset requires a free Kaggle account and API token
(kaggle.com/settings → API → Create New Token → save as `~/.kaggle/kaggle.json`,
or set `KAGGLE_USERNAME`/`KAGGLE_KEY` in `.env`).

```bash
python scripts/download_dataset.py   # -> data/raw/creditcard.csv
python scripts/load_data.py          # synthesizes entities, loads transactions
```

`load_data.py` synthesizes 2,000 customers / ~4,000 cards / 300 merchants
by default (`--customers`, `--merchants` to adjust), then streams the
285K-row CSV into `transactions` + `transaction_features` in batches
(`--batch-size`, default 5,000) using `INSERT ... executemany` rather than
the ORM, since row-by-row ORM inserts are far too slow at this volume.

Re-running against a non-empty database will duplicate synthesized
entities — truncate first if you need a clean reload:

```sql
TRUNCATE TABLE transaction_features, transactions, cards, accounts,
  customers, merchants, merchant_categories RESTART IDENTITY CASCADE;
```

## Project structure

```
fraud-detection-db/
├── app/
│   ├── config.py         # DATABASE_URL from env
│   ├── db.py              # SQLAlchemy engine/session/Base
│   └── models.py           # ORM models
├── alembic/
│   └── versions/           # schema migrations, incl. detection views
├── sql/
│   └── detection_views.sql # source of truth for the detection views
├── scripts/
│   ├── download_dataset.py # pulls the Kaggle dataset
│   └── load_data.py        # synthesizes entities, loads transactions
├── docker-compose.yml
└── requirements.txt
```

## Architecture reference

[docs/architecture.html](docs/architecture.html) — a standalone reference
explaining what Alembic does (the migration chain, `alembic_version`, what
`--autogenerate` can and can't see) and how this project's six layers fit
together (infra → schema → data access → pipeline → detection logic →
consumers), with the actual migration ids and file paths from this repo.
Open it directly in a browser.

## Validation

See [docs/VALIDATION.md](docs/VALIDATION.md) for the checks run against
this schema/pipeline (migration state, index usage via `EXPLAIN ANALYZE`,
an end-to-end smoke test against synthetic data, and the real-dataset
row-count/fraud-rate cross-check) — runnable independently to re-verify
any of it.

## Known open items

- Card/merchant assignment for each transaction is uniform-random — a more
  realistic loader would give each synthetic card a small set of "regular"
  merchants and bias normal transactions toward them, making the velocity
  and anomaly signals easier to eyeball against known-fraud rows.
- No API/service layer — this is the data layer only, queried directly via
  `psql`/SQLAlchemy. A REST layer (FastAPI) would be a natural next step
  if this needs to back an actual application.
- Detection thresholds (`>= 5` transactions/hour, `> 3` stddev) are
  illustrative, not tuned against this dataset's actual fraud
  distribution.

## License

Licensed under the [Apache License 2.0](LICENSE).

Releases up to and including commit `847d040` were published under the MIT
license and remain available under those terms.
