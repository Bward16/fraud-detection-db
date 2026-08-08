"""Generate a small synthetic CSV matching the Kaggle creditcard.csv schema
(Time, V1..V28, Amount, Class), for smoke-testing the pipeline without
needing real Kaggle credentials. See docs/VALIDATION.md.
"""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=500)
    parser.add_argument("--fraud-rate", type=float, default=0.02)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--out",
        type=Path,
        default=Path(__file__).resolve().parent.parent / "data" / "raw" / "sample_creditcard.csv",
    )
    args = parser.parse_args()

    rng = np.random.default_rng(args.seed)

    data = {"Time": np.sort(rng.uniform(0, 172792, args.rows))}
    for i in range(1, 29):
        data[f"V{i}"] = rng.normal(0, 1, args.rows)
    data["Amount"] = np.round(rng.exponential(50, args.rows), 2)
    data["Class"] = rng.choice(
        [0, 1], size=args.rows, p=[1 - args.fraud_rate, args.fraud_rate]
    )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(data).to_csv(args.out, index=False)
    print(f"Wrote {args.rows} synthetic rows to {args.out}")


if __name__ == "__main__":
    main()
