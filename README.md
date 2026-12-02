# Marketing Analytics Toolkit

[![tests](https://github.com/zackhmartin-dot/marketing-analytics-toolkit/actions/workflows/tests.yml/badge.svg)](https://github.com/zackhmartin-dot/marketing-analytics-toolkit/actions/workflows/tests.yml)

Four small, tested, dependency-light tools for marketing measurement and workflow. All data is synthetic.

| Tool | What it does | Run it |
|---|---|---|
| **MMM** (`mmm/`) | A readable marketing mix model: adstock, saturation, holdout error, bootstrap ranges, and a capped budget scenario | `python3 mmm/mmm.py data/sample_weekly.csv --channels meta,search,tv --controls promo` |
| **Dashboard** (`dashboard/`) | Turns a weekly metrics CSV into one standalone HTML dashboard (inline SVG, no external requests) | `python3 dashboard/build_dashboard.py data/sample_metrics.csv out.html` |
| **Inbox triage scorer** (`inbox/`) | Reference scorer for the `daily-inbox-triage` skill: filters bulk, ranks the rest 0 to 100 on five factors, prints the reasoning | `python3 inbox/inbox_triage.py data/sample_inbox.json --me jordan@northwind-demo.example --own-domain northwind-demo.example --vip dana.cho@northwind-demo.example --now 2026-12-02T07:30` |
| **UTM linter** (`utm/`) | Checks UTM-tagged URLs against a naming standard and fixes the mechanical issues | `python3 utm/utm_lint.py utm/sample_urls.csv` |

![Sample dashboard](docs/dashboard-preview.svg)

## Why this exists

These are the reference implementations behind the skills in the companion repo **claude-marketing-skills** (`mmm-analyst`, `marketing-dashboard-creator`, `utm-naming-governor`, `daily-inbox-triage`). The skills tell Claude how to reason. This code shows the math working.

## The MMM, honestly

Tested on synthetic data with known true parameters over 8 seeds:

- Holdout error (12 weeks): **2.4% to 3.8%**. It forecasts well.
- Per-channel return per dollar vs. truth: **median ratio 1.05, but a range of 0.70 to 1.88**. A typical channel is off by about 30%.
- The bootstrap 10th to 90th percentile range contains the truth **71%** of the time, slightly overconfident.

Read [`docs/methodology.md`](docs/methodology.md) for the model, the results table, and why returns are only roughly recoverable. In short: treat MMM output as a hypothesis to confirm with an experiment.

This is an independent teaching implementation. It is not affiliated with, and does not replicate, Triple Whale or any other commercial product.

## Setup

```
pip install -r requirements.txt     # numpy and scipy, used by the MMM only
python3 -I -m unittest discover -s tests
```

The dashboard and UTM linter use only the Python standard library.

## Regenerate the sample data

```
cd mmm && python3 generate_sample_data.py ../data
python3 dashboard/generate_sample_metrics.py data/sample_metrics.csv
```

`data/true_parameters.json` holds the values used to generate the MMM data.

```
python3 inbox/generate_sample_inbox.py data/sample_inbox.json
```

The inbox is entirely fictional (reserved `.example` domains). `docs/sample_inbox_briefing.txt` is the scorer's real output on it.

## Tests

67 unit tests cover the transforms, data checks, model fit, a loose recovery band, scenario constraints, KPI math (recomputed by hand), HTML escaping, linter behavior, and the inbox scorer (deadline parsing, bulk and scam filtering, scoring, tie-breaks, and a 228-message synthetic inbox). They run in GitHub Actions on every push.

## License

MIT. See `LICENSE`.
