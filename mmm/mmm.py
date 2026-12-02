#!/usr/bin/env python3
"""A small, transparent marketing mix model (MMM).

Model (weekly data):
    revenue_t = baseline_t + sum_c beta_c * hill(adstock(spend_c)_t; K_c, S_c) + noise
    baseline_t = intercept + trend * t + seasonality (Fourier terms) + control effects

Estimation:
    - adstock: geometric carryover, a_t = x_t + decay * a_{t-1}
    - saturation: Hill curve, h(a) = a^S / (a^S + K^S), with K as a fraction of the
      channel's max adstocked value
    - channel effects constrained to be non-negative (bounded least squares)
    - per-channel (decay, K) chosen by coordinate descent over a small grid,
      scored by training error; shape S is fixed (default 1.0) to limit overfitting

This is a teaching and reference implementation built from publicly described MMM
practice. It is NOT a copy of, and is not affiliated with, any commercial product.
Read docs/methodology.md for limits before using it on real data.

Usage:
    python3 mmm.py data/sample_weekly.csv --channels meta,search,tv --out results.json
"""
import argparse
import csv
import json
import sys
from itertools import product

import numpy as np
from scipy.optimize import lsq_linear

DECAY_GRID = (0.0, 0.2, 0.4, 0.6, 0.8)
K_GRID = (0.2, 0.35, 0.5, 0.7, 1.0)


# ---------- transforms ----------

def adstock(x, decay):
    out = np.zeros(len(x))
    carry = 0.0
    for i, v in enumerate(x):
        carry = v + decay * carry
        out[i] = carry
    return out


def hill(a, k_abs, shape):
    a = np.asarray(a, dtype=float)
    if k_abs <= 0:
        return np.zeros_like(a)
    num = np.power(a, shape)
    return num / (num + k_abs ** shape)


def fourier_terms(n, period=52.0, order=2):
    t = np.arange(n)
    cols = []
    for k in range(1, order + 1):
        cols.append(np.sin(2 * np.pi * k * t / period))
        cols.append(np.cos(2 * np.pi * k * t / period))
    return np.column_stack(cols)


# ---------- data ----------

def load_csv(path, channels, target="revenue", controls=()):
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ValueError("empty file")
    needed = [target, *channels, *controls]
    missing = [c for c in needed if c not in rows[0]]
    if missing:
        raise ValueError(f"missing columns: {missing}")
    y = np.array([float(r[target]) for r in rows])
    spend = {c: np.array([float(r[c]) for r in rows]) for c in channels}
    ctrl = {c: np.array([float(r[c]) for r in rows]) for c in controls}
    dates = [r.get("week", str(i)) for i, r in enumerate(rows)]
    return dates, y, spend, ctrl


def check_data(y, spend):
    """Return a list of human-readable data-readiness warnings."""
    warnings = []
    n = len(y)
    if n < 104:
        warnings.append(f"only {n} weeks of data; two years (104) or more is recommended")
    if np.any(y < 0):
        warnings.append("negative revenue values found")
    names = list(spend)
    if n < 10 * (len(names) + 1):
        warnings.append("few weeks per channel; estimates will be unstable")
    for c in names:
        x = spend[c]
        if np.any(x < 0):
            warnings.append(f"{c}: negative spend values")
        mean = x.mean()
        if mean > 0 and x.std() / mean < 0.15:
            warnings.append(f"{c}: spend barely varies; its effect cannot be separated from baseline")
    if len(names) > 1:
        mat = np.corrcoef(np.vstack([spend[c] for c in names]))
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                if abs(mat[i, j]) > 0.8:
                    warnings.append(f"{names[i]} and {names[j]} spend move together (corr {mat[i, j]:.2f})")
    return warnings


# ---------- model ----------

class MMM:
    def __init__(self, channels, shape=1.0, fourier_order=2):
        self.channels = list(channels)
        self.shape = shape
        self.fourier_order = fourier_order
        self.params = {}
        self.coef = None

    def _channel_feature(self, x, decay, k_frac, ref_max=None):
        a = adstock(x, decay)
        ref = ref_max if ref_max is not None else a.max()
        k_abs = k_frac * ref if ref > 0 else 0.0
        return hill(a, k_abs, self.shape), ref

    def _base_matrix(self, n, controls):
        # trend in years, independent of series length so holdout prediction is consistent
        cols = [np.ones(n), np.arange(n) / 52.0]
        mats = [np.column_stack(cols), fourier_terms(n, order=self.fourier_order)]
        if controls:
            mats.append(np.column_stack([controls[c] for c in controls]))
        return np.hstack(mats)

    def _design(self, spend, controls, params, refs=None):
        n = len(next(iter(spend.values())))
        base = self._base_matrix(n, controls)
        feats, new_refs = [], {}
        for c in self.channels:
            f, ref = self._channel_feature(
                spend[c], params[c][0], params[c][1], None if refs is None else refs[c]
            )
            feats.append(f)
            new_refs[c] = ref
        X = np.hstack([base, np.column_stack(feats)])
        return X, base.shape[1], new_refs

    def _solve(self, X, y, n_base):
        # channel coefficients (last columns) are >= 0; baseline columns are free
        lb = np.concatenate([np.full(n_base, -np.inf), np.zeros(X.shape[1] - n_base)])
        ub = np.full(X.shape[1], np.inf)
        scale = np.maximum(np.abs(X).max(axis=0), 1e-9)
        # scaling columns by a positive factor leaves 0 and +/-inf bounds unchanged
        res = lsq_linear(X / scale, y, bounds=(lb, ub))
        return res.x / scale

    def fit(self, spend, y, controls=None, sweeps=2):
        controls = controls or {}
        self.controls = controls
        params = {c: (0.4, 0.5) for c in self.channels}
        best_err = np.inf
        for _ in range(sweeps):
            for c in self.channels:
                best_local = (params[c], best_err)
                for decay, k in product(DECAY_GRID, K_GRID):
                    trial = dict(params)
                    trial[c] = (decay, k)
                    X, nb, _ = self._design(spend, controls, trial)
                    coef = self._solve(X, y, nb)
                    err = float(np.sum((y - X @ coef) ** 2))
                    if err < best_local[1]:
                        best_local = ((decay, k), err)
                params[c] = best_local[0]
                best_err = best_local[1]
        X, nb, refs = self._design(spend, controls, params)
        self.coef = self._solve(X, y, nb)
        self.params = params
        self.refs = refs
        self.n_base = nb
        self.fitted = X @ self.coef
        self.train_mape = mape(y, self.fitted)
        return self

    def predict(self, spend, controls=None, ref_from_training=True):
        if controls is None:
            controls = self.controls
        X, _, _ = self._design(spend, controls, self.params, self.refs if ref_from_training else None)
        return X @ self.coef

    def contributions(self, spend, controls=None):
        if controls is None:
            controls = self.controls
        X, nb, _ = self._design(spend, controls, self.params, self.refs)
        out = {}
        for i, c in enumerate(self.channels):
            out[c] = X[:, nb + i] * self.coef[nb + i]
        return out

    def marginal_roas(self, spend, delta=0.01):
        """Steady-state marginal return: extra revenue per extra dollar if the
        channel's weekly spend were raised by `delta` (fraction) in every week and
        carryover were allowed to build up."""
        controls = self.controls
        base_pred = self.predict(spend, controls)
        result = {}
        for c in self.channels:
            bumped = {k: v.copy() for k, v in spend.items()}
            bumped[c] = bumped[c] * (1 + delta)
            extra_rev = float(np.sum(self.predict(bumped, controls) - base_pred))
            extra_spend = float(np.sum(spend[c]) * delta)
            result[c] = extra_rev / extra_spend if extra_spend > 0 else float("nan")
        return result


# ---------- metrics and uncertainty ----------

def mape(y, yhat):
    y = np.asarray(y, dtype=float)
    mask = y != 0
    return float(np.mean(np.abs((y[mask] - yhat[mask]) / y[mask])))


def holdout_mape(channels, spend, y, controls=None, holdout=12):
    n = len(y)
    if n <= holdout + 26:
        return None
    controls = controls or {}
    tr = slice(0, n - holdout)
    te = slice(n - holdout, n)
    m = MMM(channels).fit({c: spend[c][tr] for c in channels}, y[tr],
                          {c: v[tr] for c, v in controls.items()})
    # refit-free prediction for the holdout: extend adstock over full series, take the tail
    full_pred = m.predict({c: spend[c] for c in channels}, controls)
    # baseline columns depend on time index, so use the full-series design with fitted coefficients
    return mape(y[te], full_pred[te])


def block_bootstrap(channels, spend, y, controls=None, n_boot=50, block=8, seed=0):
    """Residual block bootstrap: refit on y* = fitted + resampled residual blocks."""
    controls = controls or {}
    rng = np.random.default_rng(seed)
    base = MMM(channels).fit(spend, y, controls)
    resid = y - base.fitted
    n = len(y)
    draws = {c: [] for c in channels}
    for _ in range(n_boot):
        pieces = []
        while sum(len(p) for p in pieces) < n:
            start = rng.integers(0, max(n - block, 1))
            pieces.append(resid[start:start + block])
        r = np.concatenate(pieces)[:n]
        m = MMM(channels).fit(spend, base.fitted + r, controls, sweeps=1)
        contrib = m.contributions(spend, controls)
        for c in channels:
            total_spend = spend[c].sum()
            draws[c].append(contrib[c].sum() / total_spend if total_spend > 0 else np.nan)
    return {c: (float(np.nanpercentile(v, 10)), float(np.nanpercentile(v, 90))) for c, v in draws.items()}


# ---------- budget scenarios ----------

def greedy_reallocate(model, spend, max_shift=0.25, start_step=0.05, min_step=0.002, max_iter=400):
    """Hill-climb a budget reallocation at constant total spend.

    Tries moving a slice of budget from each channel to each other channel, accepts a
    move only if predicted revenue rises, and halves the slice when no move helps.
    No channel may move more than `max_shift` (fraction of its current spend) from
    where it started. This is a planning estimate, not a forecast."""
    chans = model.channels
    current = {c: float(spend[c].sum()) for c in chans}
    plan = dict(current)
    total = sum(current.values())

    def scaled_spend(p):
        return {c: spend[c] * (p[c] / current[c]) if current[c] > 0 else spend[c] for c in chans}

    def revenue(p):
        return float(model.predict(scaled_spend(p)).sum())

    best = revenue(plan)
    base_rev = best
    step = start_step
    it = 0
    while step >= min_step and it < max_iter:
        it += 1
        improved = False
        for src in chans:
            for dst in chans:
                if src == dst:
                    continue
                amount = total * step
                amount = min(amount, plan[src] - current[src] * (1 - max_shift),
                             current[dst] * (1 + max_shift) - plan[dst])
                if amount <= 0:
                    continue
                trial = dict(plan)
                trial[src] -= amount
                trial[dst] += amount
                r = revenue(trial)
                if r > best + 1e-6:
                    plan, best, improved = trial, r, True
        if not improved:
            step /= 2
    return {
        "current_spend": current,
        "proposed_spend": plan,
        "estimated_revenue_change": best - base_rev,
        "note": "Planning estimate from a fitted model. Validate with a test before shifting real budget.",
    }


# ---------- CLI ----------

def run(path, channels, controls=(), holdout=12, boot=50):
    dates, y, spend, ctrl = load_csv(path, channels, controls=controls)
    warnings = check_data(y, spend)
    model = MMM(channels).fit(spend, y, ctrl)
    contrib = model.contributions(spend, ctrl)
    mroas = model.marginal_roas(spend)
    ci = block_bootstrap(channels, spend, y, ctrl, n_boot=boot)
    hold = holdout_mape(channels, spend, y, ctrl, holdout=holdout)
    out = {
        "weeks": len(y),
        "warnings": warnings,
        "train_mape": model.train_mape,
        "holdout_mape": hold,
        "channels": {},
    }
    for c in channels:
        total_spend = float(spend[c].sum())
        total_contrib = float(contrib[c].sum())
        out["channels"][c] = {
            "spend": total_spend,
            "contribution": total_contrib,
            "avg_return_per_dollar": total_contrib / total_spend if total_spend else None,
            "avg_return_range_p10_p90": ci[c],
            "marginal_return_per_dollar": mroas[c],
            "decay": model.params[c][0],
            "half_saturation_fraction": model.params[c][1],
        }
    out["scenario"] = greedy_reallocate(model, spend)
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("csv")
    p.add_argument("--channels", required=True, help="comma-separated spend columns")
    p.add_argument("--controls", default="", help="comma-separated control columns")
    p.add_argument("--holdout", type=int, default=12)
    p.add_argument("--boot", type=int, default=50)
    p.add_argument("--out", default="")
    args = p.parse_args(argv)
    channels = [c for c in args.channels.split(",") if c]
    controls = [c for c in args.controls.split(",") if c]
    try:
        result = run(args.csv, channels, controls, args.holdout, args.boot)
    except (ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    text = json.dumps(result, indent=2)
    if args.out:
        with open(args.out, "w") as f:
            f.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
