"""deterministic amount baseline window

Rebuilds v_amount_anomalies so the trailing baseline uses a RANGE frame with
EXCLUDE GROUP instead of ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING.

A ROWS frame is positional, and the position of rows sharing an occurred_at
value is not determined by the query, so a card with tied timestamps could
produce different trailing averages for identical data. The RANGE frame is
defined by the ORDER BY value, so tied rows form a single peer group and
EXCLUDE GROUP removes the whole group, leaving exactly the transactions at
strictly earlier timestamps.

Revision ID: 8f31c7d90b42
Revises: c34f4b0452dc
Create Date: 2026-09-06 16:20:00.000000

"""
from typing import Sequence, Union

from alembic import op

revision: str = '8f31c7d90b42'
down_revision: Union[str, None] = 'c34f4b0452dc'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NEW_WINDOW = """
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
        RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        EXCLUDE GROUP
    )
) card_amount_stats
"""

OLD_WINDOW = """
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
) card_amount_stats
"""


def upgrade() -> None:
    op.execute(NEW_WINDOW)


def downgrade() -> None:
    op.execute(OLD_WINDOW)
