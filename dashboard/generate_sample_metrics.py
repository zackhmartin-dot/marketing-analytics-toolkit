#!/usr/bin/env python3
"""Generate a small, fully fictional weekly metrics file for the dashboard demo.

Usage: python3 generate_sample_metrics.py [out.csv]
"""
import csv
import sys
from datetime import date, timedelta

import numpy as np

CHANNELS = {
    # name: (weekly spend, cpm, ctr, cvr, avg order value)
    "Search": (9000, 28.0, 0.045, 0.060, 82.0),
    "Social": (12000, 11.0, 0.011, 0.018, 74.0),
    "Video": (7000, 9.0, 0.007, 0.012, 95.0),
    "Email": (5000, 4.0, 0.030, 0.045, 90.0),
}


def build(weeks=12, seed=11, start=date(2026, 8, 3)):
    rng = np.random.default_rng(seed)
    rows = []
    for w in range(weeks):
        week_start = start + timedelta(weeks=w)
        for ch, (spend, cpm, ctr, cvr, aov) in CHANNELS.items():
            s = spend * rng.uniform(0.85, 1.15)
            impressions = s / cpm * 1000
            clicks = impressions * ctr * rng.uniform(0.9, 1.1)
            conversions = clicks * cvr * rng.uniform(0.85, 1.15)
            revenue = conversions * aov * rng.uniform(0.92, 1.08)
            rows.append([week_start.isoformat(), ch, round(s, 2), int(impressions),
                         int(clicks), int(conversions), round(revenue, 2)])
    return rows


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "../data/sample_metrics.csv"
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["week_start", "channel", "spend", "impressions", "clicks", "conversions", "revenue"])
        w.writerows(build())
    print(f"wrote {out}")
