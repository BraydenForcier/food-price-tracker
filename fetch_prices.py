"""
Step 1: pull U.S. average retail food prices from the BLS public API
and save them to data/prices.csv.

Run:  pip install requests pandas
      python fetch_prices.py

No API key needed for v1 (25 requests/day, up to 10 years of data).
A free key (https://data.bls.gov/registrationEngine/) allows 20 years and
more requests. If you get one, set it as an environment variable:
      BLS_API_KEY=yourkey
"""
import os
import sys
import time
from pathlib import Path

import pandas as pd
import requests

# Series IDs are the BLS "Average Price Data" (APU) series.
# VERIFY each one prints sensible values the first time you run this.
SERIES = {
    "APU0000708111": ("Eggs, grade A large", "per dozen"),
    "APU0000703112": ("Ground beef, 100%", "per lb"),
    "APU0000717311": ("Coffee, ground roast", "per lb"),
    "APU0000709112": ("Milk, whole", "per gallon"),
    "APU0000702111": ("Bread, white", "per lb"),
    "APU0000711211": ("Bananas", "per lb"),
    "APU0000FF1101": ("Chicken breast, boneless", "per lb"),
    "APU0000704111": ("Bacon, sliced", "per lb"),
    "APU0000712311": ("Tomatoes, field grown", "per lb"),
    "APU0000701111": ("Flour, white", "per lb"),
}

KEY = os.environ.get("BLS_API_KEY")
URL = (
    "https://api.bls.gov/publicAPI/v2/timeseries/data/"
    if KEY
    else "https://api.bls.gov/publicAPI/v1/timeseries/data/"
)
OUT = Path("data/prices.csv")


def fetch(start_year: int, end_year: int) -> pd.DataFrame:
    payload = {
        "seriesid": list(SERIES),
        "startyear": str(start_year),
        "endyear": str(end_year),
    }
    if KEY:
        payload["registrationkey"] = KEY

    for attempt in range(3):
        try:
            r = requests.post(URL, json=payload, timeout=30)
            r.raise_for_status()
            body = r.json()
            break
        except (requests.RequestException, ValueError) as e:
            print(f"Attempt {attempt + 1} failed: {e}")
            time.sleep(2 * (attempt + 1))
    else:
        sys.exit("Could not reach the BLS API after 3 tries.")

    if body.get("status") != "REQUEST_SUCCEEDED":
        sys.exit(f"BLS returned: {body.get('status')} {body.get('message')}")
    for m in body.get("message", []):
        print("BLS note:", m)

    rows = []
    for s in body["Results"]["series"]:
        sid = s["seriesID"]
        name, unit = SERIES[sid]
        for d in s["data"]:
            if not d["period"].startswith("M") or d["period"] == "M13":
                continue  # skip annual averages
            if d["value"] in ("-", ""):
                continue  # BLS uses "-" for missing months
            rows.append(
                {
                    "series_id": sid,
                    "item": name,
                    "unit": unit,
                    "date": pd.Timestamp(int(d["year"]), int(d["period"][1:]), 1),
                    "price": float(d["value"]),
                }
            )
    df = pd.DataFrame(rows).sort_values(["item", "date"]).reset_index(drop=True)
    return df


def main():
    this_year = pd.Timestamp.today().year
    span = 19 if KEY else 9  # v1 allows 10 years, v2 allows 20
    df = fetch(this_year - span, this_year)

    OUT.parent.mkdir(exist_ok=True)
    df.to_csv(OUT, index=False)

    print(f"\nSaved {len(df)} rows to {OUT}\n")
    summary = df.groupby("item").agg(
        first=("date", "min"), last=("date", "max"), latest_price=("price", "last")
    )
    print(summary.to_string())

    missing = set(SERIES) - set(df["series_id"])
    if missing:
        print("\nNo data returned for:", ", ".join(sorted(missing)))
        print("Check these series IDs on https://data.bls.gov/")


if __name__ == "__main__":
    main()
