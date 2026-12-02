#!/usr/bin/env python3
"""Build a standalone HTML marketing dashboard from a weekly metrics CSV.

Input columns: week_start, channel, spend, impressions, clicks, conversions, revenue
Output: one self-contained HTML file (inline CSS and SVG, no external requests).

Headline KPIs compare the latest N weeks (default 4) with the N weeks before.
Definitions:
    ROAS = revenue / spend          CPA = spend / conversions
    CTR  = clicks / impressions     CVR = conversions / clicks

Usage: python3 build_dashboard.py metrics.csv out.html [--window 4] [--title "..."]
"""
import argparse
import csv
import html
import sys
from collections import defaultdict

FIELDS = ["spend", "impressions", "clicks", "conversions", "revenue"]


def load(path):
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    need = ["week_start", "channel", *FIELDS]
    if not rows:
        raise ValueError("no rows")
    missing = [c for c in need if c not in rows[0]]
    if missing:
        raise ValueError(f"missing columns: {missing}")
    out = []
    for r in rows:
        rec = {"week_start": r["week_start"], "channel": r["channel"]}
        for k in FIELDS:
            rec[k] = float(r[k])
        out.append(rec)
    return out


def safe_div(a, b):
    return a / b if b else None


def totals(rows):
    t = {k: sum(r[k] for r in rows) for k in FIELDS}
    t["roas"] = safe_div(t["revenue"], t["spend"])
    t["cpa"] = safe_div(t["spend"], t["conversions"])
    t["ctr"] = safe_div(t["clicks"], t["impressions"])
    t["cvr"] = safe_div(t["conversions"], t["clicks"])
    return t


def pct_change(new, old):
    if new is None or old in (None, 0):
        return None
    return (new - old) / old


def data_notes(rows, weeks):
    notes = []
    per_week = defaultdict(int)
    for r in rows:
        per_week[r["week_start"]] += 1
    counts = set(per_week.values())
    if len(counts) > 1:
        notes.append("Some weeks have a different number of channel rows. Check for missing data.")
    for r in rows:
        if r["spend"] == 0 and (r["revenue"] > 0 or r["conversions"] > 0):
            notes.append(f"{r['channel']} {r['week_start']}: zero spend with revenue or conversions.")
        if r["clicks"] > r["impressions"]:
            notes.append(f"{r['channel']} {r['week_start']}: clicks exceed impressions.")
    if len(weeks) < 8:
        notes.append("Fewer than 8 weeks of data. Normal week-to-week variation is unknown.")
    return notes or ["No data-quality flags raised by the automated checks."]


def fmt_money(v):
    return "n/a" if v is None else f"${v:,.0f}"


def fmt_ratio(v):
    return "n/a" if v is None else f"{v:,.2f}"


def fmt_pct(v, signed=False):
    if v is None:
        return "n/a"
    return f"{v * 100:+.1f}%" if signed else f"{v * 100:.2f}%"


def line_chart(xs, ys, title, color="#1f5f8b", width=420, height=170):
    pad_l, pad_r, pad_t, pad_b = 52, 12, 12, 28
    lo, hi = 0.0, max(ys) * 1.1 if ys and max(ys) > 0 else 1.0
    pw, ph = width - pad_l - pad_r, height - pad_t - pad_b

    def X(i):
        return pad_l + (pw * i / (len(xs) - 1) if len(xs) > 1 else pw / 2)

    def Y(v):
        return pad_t + ph - (v - lo) / (hi - lo) * ph

    pts = " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(ys))
    ticks = [0, hi / 2, hi]
    grid = "".join(
        f'<line x1="{pad_l}" x2="{width - pad_r}" y1="{Y(t):.1f}" y2="{Y(t):.1f}" stroke="#d8dde3"/>'
        f'<text x="{pad_l - 6}" y="{Y(t) + 4:.1f}" text-anchor="end" font-size="10" fill="#444">{t:,.0f}</text>'
        for t in ticks
    )
    labels = "".join(
        f'<text x="{X(i):.1f}" y="{height - 8}" text-anchor="middle" font-size="9" fill="#444">{html.escape(xs[i][5:])}</text>'
        for i in range(0, len(xs), max(1, len(xs) // 6))
    )
    dots = "".join(f'<circle cx="{X(i):.1f}" cy="{Y(v):.1f}" r="2.5" fill="{color}"/>' for i, v in enumerate(ys))
    return (f'<figure><figcaption>{html.escape(title)}</figcaption>'
            f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{html.escape(title)}">'
            f'{grid}<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2"/>{dots}{labels}</svg></figure>')


def bar_chart(items, title, width=420, row_h=26):
    items = sorted(items, key=lambda kv: (kv[1] is None, -(kv[1] or 0)))
    mx = max([v for _, v in items if v is not None] or [1])
    height = row_h * len(items) + 10
    rows = []
    for i, (name, v) in enumerate(items):
        y = 5 + i * row_h
        w = 0 if v is None else (width - 170) * v / mx
        label = "n/a" if v is None else f"{v:,.2f}"
        rows.append(
            f'<text x="0" y="{y + 15}" font-size="12" fill="#222">{html.escape(name)}</text>'
            f'<rect x="90" y="{y + 3}" width="{w:.1f}" height="16" fill="#1f5f8b"/>'
            f'<text x="{90 + w + 6:.1f}" y="{y + 15}" font-size="12" fill="#222">{label}</text>')
    return (f'<figure><figcaption>{html.escape(title)}</figcaption>'
            f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{html.escape(title)}">{"".join(rows)}</svg></figure>')


def build(rows, window=4, title="Marketing performance"):
    weeks = sorted({r["week_start"] for r in rows})
    if len(weeks) < window * 2:
        window = max(1, len(weeks) // 2)
    cur_w, prev_w = weeks[-window:], weeks[-2 * window:-window]
    cur = totals([r for r in rows if r["week_start"] in cur_w])
    prev = totals([r for r in rows if r["week_start"] in prev_w])

    kpis = [("Revenue", "revenue", fmt_money, True), ("Spend", "spend", fmt_money, False),
            ("ROAS", "roas", fmt_ratio, True), ("CPA", "cpa", fmt_money, False),
            ("Conversions", "conversions", lambda v: f"{v:,.0f}", True)]
    cards = []
    for label, key, f, up_good in kpis:
        ch = pct_change(cur[key], prev[key])
        arrow = "" if ch is None else ("up" if ch > 0 else "down" if ch < 0 else "flat")
        cards.append(
            f'<div class="card"><div class="k">{label}</div><div class="v">{f(cur[key])}</div>'
            f'<div class="d">{fmt_pct(ch, True)} {arrow} vs prior {window} wks ({f(prev[key])})</div></div>')

    weekly_rev = [sum(r["revenue"] for r in rows if r["week_start"] == w) for w in weeks]
    weekly_spend = [sum(r["spend"] for r in rows if r["week_start"] == w) for w in weeks]
    by_ch = defaultdict(list)
    for r in rows:
        if r["week_start"] in cur_w:
            by_ch[r["channel"]].append(r)
    ch_tot = {c: totals(v) for c, v in by_ch.items()}

    table_rows = "".join(
        f'<tr><td>{html.escape(c)}</td><td>{fmt_money(t["spend"])}</td><td>{fmt_money(t["revenue"])}</td>'
        f'<td>{fmt_ratio(t["roas"])}</td><td>{fmt_money(t["cpa"])}</td><td>{fmt_pct(t["ctr"])}</td><td>{fmt_pct(t["cvr"])}</td></tr>'
        for c, t in sorted(ch_tot.items(), key=lambda kv: -kv[1]["spend"]))
    notes = "".join(f"<li>{html.escape(n)}</li>" for n in data_notes(rows, weeks))

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title>
<style>
body{{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;background:#f6f7f9;color:#1b1f24}}
main{{max-width:960px;margin:0 auto;padding:24px 16px}}
h1{{font-size:22px;margin:0 0 4px}} .sub{{color:#555;font-size:13px;margin-bottom:18px}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin-bottom:18px}}
.card{{background:#fff;border:1px solid #dde1e6;border-radius:6px;padding:12px}}
.k{{font-size:12px;color:#555}} .v{{font-size:24px;font-weight:600;margin:2px 0}} .d{{font-size:12px;color:#333}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:14px;margin-bottom:18px}}
figure{{margin:0;background:#fff;border:1px solid #dde1e6;border-radius:6px;padding:10px}}
figcaption{{font-size:13px;font-weight:600;margin-bottom:6px}} svg{{width:100%;height:auto}}
table{{width:100%;border-collapse:collapse;background:#fff;font-size:13px}}
th,td{{text-align:right;padding:7px 8px;border-bottom:1px solid #e6e9ed}} th:first-child,td:first-child{{text-align:left}}
th{{background:#eef1f4}} .notes{{font-size:13px;background:#fff;border:1px solid #dde1e6;border-radius:6px;padding:10px 10px 10px 28px}}
</style></head><body><main>
<h1>{html.escape(title)}</h1>
<div class="sub">Latest {window} weeks ({cur_w[0]} to {cur_w[-1]}) vs prior {window}. Sample data, fictional. ROAS = revenue / spend. CPA = spend / conversions.</div>
<section class="cards">{''.join(cards)}</section>
<section class="grid">{line_chart(weeks, weekly_rev, "Weekly revenue ($)")}{line_chart(weeks, weekly_spend, "Weekly spend ($)", "#7a4a1f")}
{bar_chart([(c, t["roas"]) for c, t in ch_tot.items()], f"ROAS by channel (latest {window} weeks)")}</section>
<h2 style="font-size:15px">Channel detail (latest {window} weeks)</h2>
<table><thead><tr><th>Channel</th><th>Spend</th><th>Revenue</th><th>ROAS</th><th>CPA</th><th>CTR</th><th>CVR</th></tr></thead><tbody>{table_rows}</tbody></table>
<h2 style="font-size:15px">Data notes</h2><ul class="notes">{notes}</ul>
</main></body></html>"""


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("csv")
    p.add_argument("out")
    p.add_argument("--window", type=int, default=4)
    p.add_argument("--title", default="Marketing performance")
    a = p.parse_args(argv)
    try:
        rows = load(a.csv)
        page = build(rows, a.window, a.title)
    except (ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
