"""Download the ULB Credit Card Fraud dataset (Kaggle: mlg-ulb/creditcardfraud).

Requires Kaggle API credentials: either a `~/.kaggle/kaggle.json` file, or
KAGGLE_USERNAME / KAGGLE_KEY set in the environment (see .env.example).
Get credentials at https://www.kaggle.com/settings -> API -> Create New Token.
"""

import shutil
from pathlib import Path

import kagglehub

RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"


def main() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    path = Path(kagglehub.dataset_download("mlg-ulb/creditcardfraud"))

    csv_files = list(path.glob("*.csv"))
    if not csv_files:
        raise SystemExit(f"No CSV files found in downloaded dataset at {path}")

    for csv_file in csv_files:
        dest = RAW_DIR / csv_file.name
        shutil.copy(csv_file, dest)
        print(f"Copied {csv_file.name} -> {dest}")


if __name__ == "__main__":
    main()
