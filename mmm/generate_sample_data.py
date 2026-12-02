#!/usr/bin/env python3
"""Generate synthetic weekly data with KNOWN true parameters.

Because the truth is known, the model can be tested honestly: does it recover
channel contribution shares and ROAS ordering? All data is invented.

Usage: python3 generate_sample_data.py [out_dir] [--seed N] [--weeks N]
"""
import argparse
import csv
import json
from pathlib import Path

import numpy as np

from mmm import adstock, fourier_terms, hill

TRUE = {
    "meta":   {"mean_spend": 20000, "decay": 0.4, "k_frac": 0.5, "beta": 90000},
    "search": {"mean_spend": 15000, "decay": 0.1, "k_frac": 0.4, "beta": 60000},
    "tv":     {"mean_spend": 25000, "decay": 0.7, "k_frac": 0.7, "beta": 110000},
}
INTERCEPT = 80000
TREND = 15000
SEASON_COEF = np.array([12000, -6000, 5000, 3000])


def generate(weeks=156, seed=7):
    rng = np.random.default_rng(seed)
    t = np.arange(weeks)
    spend = {}
    for c, p in TRUE.items():
        flight = 1 + 0.5 * np.sin(2 * np.pi * (t / rng.uniform(18, 40) + rng.uniform(0, 1)))
        noise = rng.lognormal(0, 0.25, weeks)
        spend[c] = np.maximum(p["mean_spend"] * flight * noise, 0)

    promo = (rng.random(weeks) < 0.08).astype(float)
    revenue = INTERCEPT + TREND * t / (weeks - 1) + fourier_terms(weeks) @ SEASON_COEF + 20000 * promo
    contrib = {}
    for c, p in TRUE.items():
        a = adstock(spend[c], p["decay"])
        contrib[c] = p["beta"] * hill(a, p["k_frac"] * a.max(), 1.0)
        revenue = revenue + contrib[c]
    revenue = revenue + rng.normal(0, 6000, weeks)

    truth = {
        "note": "Synthetic data. These are the parameters used to generate it.",
        "weeks": weeks,
        "seed": seed,
        "channels": {
            c: {
                **TRUE[c],
                "true_total_contribution": float(contrib[c].sum()),
                "true_avg_return_per_dollar": float(contrib[c].sum() / spend[c].sum()),
            }
            for c in TRUE
        },
    }
    return spend, promo, revenue, truth


def write(out_dir, weeks=156, seed=7):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    spend, promo, revenue, truth = generate(weeks, seed)
    with open(out / "sample_weekly.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["week", "revenue", *spend.keys(), "promo"])
        for i in range(weeks):
            w.writerow([f"W{i + 1:03d}", round(revenue[i], 2),
                        *[round(spend[c][i], 2) for c in spend], int(promo[i])])
    with open(out / "true_parameters.json", "w") as f:
        json.dump(truth, f, indent=2)
    return truth


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir", nargs="?", default="../data")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--weeks", type=int, default=156)
    a = ap.parse_args()
    t = write(a.out_dir, a.weeks, a.seed)
    print(json.dumps(t["channels"], indent=2))
