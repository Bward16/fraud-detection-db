"""detection views

Revision ID: c34f4b0452dc
Revises: 2a13ac44aa4c
Create Date: 2026-08-01 10:54:39.102121

"""
from pathlib import Path
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c34f4b0452dc'
down_revision: Union[str, None] = '2a13ac44aa4c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SQL_PATH = Path(__file__).resolve().parents[2] / "sql" / "detection_views.sql"

VIEWS = [
    "v_card_velocity",
    "v_amount_anomalies",
    "v_flagged_transactions",
    "v_daily_fraud_rate_by_category",
]


def upgrade() -> None:
    op.execute(SQL_PATH.read_text())


def downgrade() -> None:
    for view in reversed(VIEWS):
        op.execute(f"DROP VIEW IF EXISTS {view}")
