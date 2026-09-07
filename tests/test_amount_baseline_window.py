"""The trailing amount baseline must not depend on row order within a timestamp.

v_amount_anomalies compares a transaction's amount against the card's own
earlier transactions. Expressing that with a positional frame
(ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) is ambiguous when a card has
two transactions sharing an occurred_at value, because nothing in the query
determines which tied row comes first. The view uses a value-based frame
(RANGE ... EXCLUDE GROUP) so tied rows form one peer group and all of them see
the same baseline.
"""

import sqlalchemy as sa

TIED_ROWS = """
WITH t (transaction_id, card_id, occurred_at, amount) AS (
    VALUES
        (1, 1, TIMESTAMPTZ '2026-01-01 10:00:00', 100.0),
        (2, 1, TIMESTAMPTZ '2026-01-01 11:00:00', 200.0),
        (3, 1, TIMESTAMPTZ '2026-01-01 12:00:00', 300.0),
        (4, 1, TIMESTAMPTZ '2026-01-01 12:00:00', 900.0)
)
SELECT
    transaction_id,
    avg(amount) OVER w AS trailing_avg_amount
FROM t
WINDOW w AS (
    PARTITION BY card_id ORDER BY occurred_at
    {frame}
)
ORDER BY transaction_id
"""

RANGE_FRAME = "RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW EXCLUDE GROUP"
ROWS_FRAME = "ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING"


def baselines(connection, frame: str) -> dict[int, float | None]:
    result = connection.execute(sa.text(TIED_ROWS.format(frame=frame)))
    return {row.transaction_id: row.trailing_avg_amount for row in result}


def test_tied_timestamps_share_one_baseline(connection):
    result = baselines(connection, RANGE_FRAME)

    assert result[1] is None
    assert float(result[2]) == 100.0
    assert float(result[3]) == 150.0
    assert float(result[4]) == 150.0


def test_positional_frame_would_disagree_between_tied_rows(connection):
    """Documents why the frame was changed: ROWS treats the tied pair unequally."""
    result = baselines(connection, ROWS_FRAME)

    # Either peer can come first; PostgreSQL does not promise their order.
    assert (float(result[3]), float(result[4])) in {(150.0, 200.0), (400.0, 150.0)}


def test_tied_row_baseline_excludes_its_own_amount(connection):
    """A tied sibling's amount must not leak into the baseline it is judged against."""
    result = baselines(connection, RANGE_FRAME)

    assert float(result[4]) == 150.0
    assert 900.0 not in {float(v) for v in result.values() if v is not None}


def test_view_uses_a_value_based_frame(connection):
    definition = connection.execute(
        sa.text("SELECT pg_get_viewdef('v_amount_anomalies'::regclass, true)")
    ).scalar_one()

    assert "EXCLUDE GROUP" in definition
    assert "ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING" not in definition


def test_velocity_view_keeps_its_interval_frame(connection):
    definition = connection.execute(
        sa.text("SELECT pg_get_viewdef('v_card_velocity'::regclass, true)")
    ).scalar_one()

    assert "'01:00:00'::interval PRECEDING" in definition


def test_opening_history_with_ties_and_single_transaction_cards(connection):
    rows = connection.execute(sa.text("""
        WITH t (id, card, time, amount) AS (VALUES
            (1, 1, 1, 100.0), (2, 1, 1, 200.0), (3, 1, 2, 300.0),
            (4, 2, 1, 100.0),
            (5, 3, 1, 100.0), (6, 3, 2, 200.0), (7, 3, 3, 300.0)
        )
        SELECT id, avg(amount) OVER w AS average, stddev_samp(amount) OVER w AS spread
        FROM t WINDOW w AS (
            PARTITION BY card ORDER BY time
            RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW EXCLUDE GROUP
        ) ORDER BY id
    """)).all()
    result = {row.id: row for row in rows}
    for id in (1, 2, 4, 5):
        assert result[id].average is None
        assert result[id].spread is None
    assert float(result[3].average) == 150.0
    assert result[3].spread > 0
    assert float(result[6].average) == 100.0
    assert result[6].spread is None
    assert result[7].spread > 0
