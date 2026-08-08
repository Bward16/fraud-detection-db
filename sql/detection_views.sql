-- SQL-based fraud detection logic.
--
-- Deliberately NOT ML: these are rule-based signals computed in the
-- database layer, the kind a fraud system would use for real-time
-- flagging before/alongside any model-based scoring.
--
-- Two rolling-window techniques used throughout, both leakage-safe
-- (only look at a card's *past* transactions, never future ones):
--   1. RANGE BETWEEN INTERVAL '1 hour' PRECEDING AND CURRENT ROW
--      -> a true time-based rolling window (not row-count based).
--   2. ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
--      -> "all prior transactions for this card", excluding the
--         current row itself, so today's outlier can't inflate its
--         own baseline.

-- 1. Rolling transaction velocity per card: how many transactions,
--    and how much money, has this card moved in the trailing hour as
--    of each transaction? Classic card-testing / rapid-fraud signal.
CREATE OR REPLACE VIEW v_card_velocity AS
SELECT
    transaction_id,
    card_id,
    occurred_at,
    amount,
    count(*) OVER w   AS txn_count_trailing_1h,
    sum(amount) OVER w AS amount_sum_trailing_1h
FROM transactions
WINDOW w AS (
    PARTITION BY card_id ORDER BY occurred_at
    RANGE BETWEEN INTERVAL '1 hour' PRECEDING AND CURRENT ROW
);

-- 2. Amount anomalies: how far is this transaction's amount from the
--    card's own historical average, in standard deviations? Computed
--    only from transactions strictly before this one, so a card's
--    first few transactions simply won't qualify (NULL stddev) rather
--    than falsely flagging against an empty/tiny baseline.
CREATE OR REPLACE VIEW v_amount_anomalies AS
SELECT
    transaction_id,
    card_id,
    occurred_at,
    amount,
    trailing_avg_amount,
    trailing_stddev_amount,
    CASE
        WHEN trailing_stddev_amount > 0
            THEN (amount - trailing_avg_amount) / trailing_stddev_amount
    END AS amount_zscore
FROM (
    SELECT
        transaction_id,
        card_id,
        occurred_at,
        amount,
        avg(amount) OVER w        AS trailing_avg_amount,
        stddev_samp(amount) OVER w AS trailing_stddev_amount
    FROM transactions
    WINDOW w AS (
        PARTITION BY card_id ORDER BY occurred_at
        ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
    )
) card_amount_stats;

-- 3. Composite rule: flag a transaction if it trips the velocity
--    threshold (>=5 transactions on the same card within an hour) or
--    the amount-anomaly threshold (>3 standard deviations from the
--    card's own trailing average).
CREATE OR REPLACE VIEW v_flagged_transactions AS
SELECT
    t.transaction_id,
    t.card_id,
    t.merchant_id,
    t.occurred_at,
    t.amount,
    t.is_fraud,
    v.txn_count_trailing_1h,
    a.amount_zscore,
    (v.txn_count_trailing_1h >= 5)  AS velocity_flag,
    (a.amount_zscore > 3)           AS amount_flag
FROM transactions t
JOIN v_card_velocity v USING (transaction_id)
JOIN v_amount_anomalies a USING (transaction_id)
WHERE v.txn_count_trailing_1h >= 5
   OR a.amount_zscore > 3;

-- 4. Time-window aggregation: daily fraud rate by merchant category.
--    Typical analytical query a fraud-ops dashboard would run.
CREATE OR REPLACE VIEW v_daily_fraud_rate_by_category AS
SELECT
    date_trunc('day', t.occurred_at) AS day,
    mc.name                          AS category,
    count(*)                         AS txn_count,
    sum(t.is_fraud::int)             AS fraud_count,
    round(100.0 * sum(t.is_fraud::int) / count(*), 3) AS fraud_rate_pct
FROM transactions t
JOIN merchants m ON m.merchant_id = t.merchant_id
JOIN merchant_categories mc ON mc.category_id = m.category_id
GROUP BY 1, 2
ORDER BY 1, 2;
