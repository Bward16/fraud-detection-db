"""Load the flat Kaggle creditcard.csv into the normalized schema.

The source CSV has no customer/account/card/merchant identifiers - just
Time, V1..V28, Amount, Class per transaction. This script synthesizes a
plausible surrounding entity graph (customers -> accounts -> cards,
and merchants -> categories) with Faker, then assigns each source row to
a random card and merchant, converting `Time` (seconds since first
transaction) into an absolute `occurred_at` timestamp.

Usage:
    python scripts/load_data.py --csv data/raw/creditcard.csv
"""

import argparse
import random
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
from faker import Faker

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import SessionLocal
from app.models import (
    Account,
    AccountStatus,
    AccountType,
    Card,
    CardNetwork,
    CardStatus,
    CardType,
    Customer,
    Merchant,
    MerchantCategory,
)

BASE_TIMESTAMP = datetime(2019, 1, 1, tzinfo=timezone.utc)

MERCHANT_CATEGORIES = [
    ("5411", "Grocery Stores"),
    ("5541", "Gas Stations"),
    ("5812", "Restaurants"),
    ("5912", "Pharmacies"),
    ("5999", "Online Retail"),
    ("4899", "Streaming / Digital Services"),
    ("4722", "Travel Agencies"),
    ("7011", "Hotels"),
    ("5732", "Electronics Stores"),
    ("4900", "Utilities"),
]

COUNTRIES = ["US", "GB", "DE", "FR", "CA", "AU"]


def seed_reference_data(session, n_customers: int, n_merchants: int, seed: int):
    fake = Faker()
    Faker.seed(seed)
    random.seed(seed)

    categories = [
        MerchantCategory(mcc_code=code, name=name) for code, name in MERCHANT_CATEGORIES
    ]
    session.add_all(categories)
    session.flush()

    merchants = [
        Merchant(
            merchant_id=uuid.uuid4(),
            name=fake.company(),
            category_id=random.choice(categories).category_id,
            country=random.choice(COUNTRIES),
        )
        for _ in range(n_merchants)
    ]
    session.add_all(merchants)

    cards = []
    for _ in range(n_customers):
        customer = Customer(
            customer_id=uuid.uuid4(),
            full_name=fake.name(),
            email=fake.unique.email(),
            country=random.choice(COUNTRIES),
        )
        session.add(customer)
        session.flush()

        for _ in range(random.randint(1, 2)):
            account = Account(
                account_id=uuid.uuid4(),
                customer_id=customer.customer_id,
                account_type=random.choice(list(AccountType)),
                status=AccountStatus.active,
            )
            session.add(account)
            session.flush()

            for _ in range(random.randint(1, 2)):
                issued_at = datetime.now(timezone.utc) - timedelta(
                    days=random.randint(30, 1500)
                )
                card = Card(
                    card_id=uuid.uuid4(),
                    account_id=account.account_id,
                    last_four=f"{random.randint(0, 9999):04d}",
                    network=random.choice(list(CardNetwork)),
                    card_type=random.choice(list(CardType)),
                    status=CardStatus.active,
                    issued_at=issued_at,
                    expires_at=issued_at + timedelta(days=365 * 4),
                )
                session.add(card)
                cards.append(card)

    session.commit()
    return [c.card_id for c in cards], [m.merchant_id for m in merchants]


def load_transactions(session, csv_path: Path, card_ids, merchant_ids, batch_size: int):
    from sqlalchemy import insert

    from app.models import Transaction, TransactionFeatures

    v_columns = [f"V{i}" for i in range(1, 29)]

    total = 0
    for chunk in pd.read_csv(csv_path, chunksize=batch_size):
        txn_rows = []
        feature_rows = []
        for row in chunk.itertuples(index=False):
            txn_id = uuid.uuid4()
            occurred_at = BASE_TIMESTAMP + timedelta(seconds=float(row.Time))
            txn_rows.append(
                {
                    "transaction_id": txn_id,
                    "card_id": random.choice(card_ids),
                    "merchant_id": random.choice(merchant_ids),
                    "occurred_at": occurred_at,
                    "amount": round(float(row.Amount), 2),
                    "is_fraud": bool(row.Class),
                }
            )
            feature_rows.append(
                {
                    "transaction_id": txn_id,
                    **{
                        f"v{i}": float(getattr(row, col))
                        for i, col in enumerate(v_columns, start=1)
                    },
                }
            )

        session.execute(insert(Transaction), txn_rows)
        session.execute(insert(TransactionFeatures), feature_rows)
        session.commit()
        total += len(txn_rows)
        print(f"  loaded {total} transactions...")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--csv",
        type=Path,
        default=Path(__file__).resolve().parent.parent / "data" / "raw" / "creditcard.csv",
    )
    parser.add_argument("--customers", type=int, default=2000)
    parser.add_argument("--merchants", type=int, default=300)
    parser.add_argument("--batch-size", type=int, default=5000)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    if not args.csv.exists():
        raise SystemExit(
            f"{args.csv} not found. Run scripts/download_dataset.py first "
            "(requires Kaggle credentials)."
        )

    session = SessionLocal()
    try:
        print(f"Seeding {args.customers} customers and {args.merchants} merchants...")
        card_ids, merchant_ids = seed_reference_data(
            session, args.customers, args.merchants, args.seed
        )
        print(f"Loading transactions from {args.csv}...")
        load_transactions(session, args.csv, card_ids, merchant_ids, args.batch_size)
    finally:
        session.close()

    print("Done.")


if __name__ == "__main__":
    main()
