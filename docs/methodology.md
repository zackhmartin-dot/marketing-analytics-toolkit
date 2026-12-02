# Methodology and limits

## What the MMM is

A small marketing mix model for weekly data, written to be readable end to end (`mmm/mmm.py`, about 300 lines). It follows publicly described practice:

```
revenue_t = intercept + trend*t + seasonality_t + control effects
          + sum over channels of  beta_c * hill( adstock(spend_c)_t )
```

- **Adstock (carryover):** `a_t = x_t + decay * a_(t-1)`. Decay is chosen per channel from {0, 0.2, 0.4, 0.6, 0.8}.
- **Saturation (diminishing returns):** Hill curve `a / (a + K)`, with shape fixed at 1.0. `K` is set as a fraction of the channel's largest adstocked value, chosen from {0.2, 0.35, 0.5, 0.7, 1.0}.
- **Baseline:** intercept, a linear trend in years, two pairs of yearly Fourier terms, and optional control columns (for example a promo flag).
- **Estimation:** channel effects are constrained to be non-negative using bounded least squares (`scipy.optimize.lsq_linear`). Decay and `K` are picked by coordinate descent over the grid, scored by training error.
- **Uncertainty:** residual block bootstrap (8-week blocks), reported as a 10th to 90th percentile range.
- **Validation:** hold out the final 12 weeks and report MAPE.
- **Budget scenario:** a constrained hill-climb that moves budget between channels at constant total, never more than 25% of any channel's current spend, accepting only moves that raise predicted revenue.

## Not affiliated

This is an independent teaching implementation. It is **not** a replica of, and is not affiliated with or endorsed by, Triple Whale or any other commercial attribution or MMM product. It does not use any vendor's proprietary method, data, or code. Triple Whale describes its own marketing mix modeling publicly as a weekly model built from spend and revenue data; this repo takes that general idea only as the starting point for a simple open example.

## How well does it work? Tested on synthetic data

The generator (`mmm/generate_sample_data.py`) creates three years of weekly data with known true parameters, so recovery can be measured. Results over 8 random seeds (156 weeks, 3 channels, a promo control, noise about 5% of revenue):

| Measure | Result |
|---|---|
| In-sample MAPE | 2.1% to 2.5% |
| 12-week holdout MAPE | 2.4% to 3.8% |
| Estimated vs. true average return per dollar, per channel (ratio) | median 1.05, range 0.70 to 1.88 |
| Typical per-channel error (mean absolute log ratio) | about 0.27, roughly 30% |
| Total attributed revenue vs. true | 0.99 to 1.48 of the truth |
| True value inside the model's 10th to 90th percentile bootstrap range | 71% of channel-seed cases (expected 80%) |

What this means:

- **The model forecasts well.** Holdout error is small.
- **Per-channel returns are only roughly recovered.** A typical channel estimate is off by about 30%, and some by almost 2x. The data had good spend variation. Real data is usually worse.
- **The bootstrap ranges are a little too narrow.** They miss the truth more often than they should, partly because they do not account for uncertainty in the grid-searched shape parameters.
- **Why:** saturation and baseline are only weakly identified. When a channel's Hill curve is nearly flat over the observed spend range, its effect looks like a constant and trades off against the intercept. This is a known property of MMM, not a bug that more tuning would remove.

The unit tests assert a deliberately loose band (per-channel ratio between 0.5 and 2.0) as a regression guard. That is **not** an accuracy claim.

## Fair use of results

- Treat contribution and marginal return as hypotheses. Confirm important decisions with a geo or holdout experiment.
- Do not move more than a modest share of budget on model output alone. The scenario function caps moves at 25% on purpose.
- With under two years of data, flat or collinear spend, or many channels relative to weeks, expect unstable results. `check_data` warns about these cases.
- The scenario estimate for the sample data is small (a predicted gain of about 0.05% of revenue, roughly $18k on $33M). That is the honest output of a model with diminishing returns and similar marginal returns across channels.

## Dashboard and UTM notes

- The dashboard computes KPIs from the input file with no external calls. Headline comparison is latest N weeks vs. prior N weeks. Unit tests recompute KPIs by hand.
- The UTM linter fixes only mechanical issues (case, spaces, special characters, duplicate parameters, keeping the first). Unknown values and missing parameters are flagged for a human decision.
- Renaming live campaigns can break historical reporting. Apply a standard to new campaigns first.

## Inbox triage scorer

`inbox/inbox_triage.py` implements the rubric in the `daily-inbox-triage` skill: time sensitivity (35), stakes (25), sender (15), directness (15), waiting (10). It first removes already-handled threads and bulk mail, holds back messages that pair urgency with a request for money or credentials from an unknown sender, and surfaces automated payment and security notices separately. Every position in the output lists the points and the evidence behind them.

Tested on a fictional 228-message inbox: 195 bulk messages filtered, 28 candidates ranked, one scam held out, one failed-payment notice surfaced. Writing the tests found two bugs in the first draft (a bare "on Friday" counted as a deadline, and equal scores reordered with input order). Both are fixed and covered.

Known limits:

- **Keywords, not understanding.** "Today" in a thank-you note can look like a deadline. A language model reading the mail beats this scorer on context. The scorer exists to make the rubric transparent and testable.
- **English only**, and weekday and month words only.
- **Thresholds are defaults.** A same-morning interview confirmation scored 67, which is "Reply today." Change the weights if hiring should outrank that.
- **Scam detection is a pattern match**, so it will miss new scams and can flag odd but legitimate mail. It lowers risk, it does not remove it.
- Times are naive local times. Handle time zones before feeding real mail.

