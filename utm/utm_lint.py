#!/usr/bin/env python3
"""Lint UTM-tagged URLs against a naming standard and print corrections.

Default standard (override with --config rules.json):
    utm_source   lowercase, from an allowed list
    utm_medium   lowercase, from an allowed list
    utm_campaign pattern yyyymm_objective_audience_offer (lowercase, underscores)
    all values   lowercase, letters/digits/hyphen/underscore only, no spaces

Input: a text or CSV file with one URL per line (or a column named "url").
Usage: python3 utm_lint.py urls.csv [--config rules.json] [--fix-csv fixed.csv]
Exit code 0 if every URL passes, 1 if any fail.
"""
import argparse
import csv
import json
import re
import sys
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

DEFAULT_RULES = {
    "sources": ["meta", "google", "linkedin", "tiktok", "snapchat", "pinterest", "newsletter", "partner"],
    "mediums": ["paid_social", "cpc", "email", "organic_social", "referral", "display", "video"],
    "campaign_pattern": r"^\d{6}_[a-z0-9]+_[a-z0-9]+_[a-z0-9]+$",
    "required": ["utm_source", "utm_medium", "utm_campaign"],
    "value_pattern": r"^[a-z0-9_-]+$",
}


def normalize(value):
    v = value.strip().lower()
    v = re.sub(r"[\s]+", "_", v)
    v = re.sub(r"[^a-z0-9_-]", "", v)
    return v


def lint_url(url, rules):
    issues = []
    parts = urlsplit(url.strip())
    params = parse_qsl(parts.query, keep_blank_values=True)
    names = [k for k, _ in params]
    for dup in {n for n in names if names.count(n) > 1}:
        issues.append(("duplicate_param", dup, "parameter appears more than once"))
    d = dict(params)
    for req in rules["required"]:
        if not d.get(req):
            issues.append(("missing", req, "required parameter missing or empty"))
    vp = re.compile(rules["value_pattern"])
    for k, v in params:
        if k.startswith("utm_") and v and not vp.match(v):
            issues.append(("format", k, f"'{v}' has uppercase, spaces, or special characters"))
    src, med, camp = d.get("utm_source", ""), d.get("utm_medium", ""), d.get("utm_campaign", "")
    if src and normalize(src) not in rules["sources"]:
        issues.append(("value", "utm_source", f"'{src}' is not in the allowed source list"))
    if med and normalize(med) not in rules["mediums"]:
        issues.append(("value", "utm_medium", f"'{med}' is not in the allowed medium list"))
    if camp and not re.match(rules["campaign_pattern"], normalize(camp)):
        issues.append(("pattern", "utm_campaign", f"'{camp}' does not match the campaign pattern"))
    if re.search(r"(?i)[\w.+-]+@[\w-]+\.[\w.]+", parts.query):
        issues.append(("privacy", "query", "query string appears to contain an email address"))
    return issues


def fix_url(url, rules):
    """Return a corrected URL if every issue is mechanical (case/spacing/chars), else None."""
    parts = urlsplit(url.strip())
    params = parse_qsl(parts.query, keep_blank_values=True)
    seen, fixed = set(), []
    for k, v in params:
        if k in seen:
            continue
        seen.add(k)
        fixed.append((k, normalize(v) if k.startswith("utm_") else v))
    new = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(fixed), parts.fragment))
    return new if not lint_url(new, rules) else None


def read_urls(path):
    with open(path, newline="") as f:
        text = f.read()
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if lines and "," in lines[0] and "url" in lines[0].lower().split(","):
        return [r["url"] for r in csv.DictReader(lines) if r.get("url")]
    return [ln.strip() for ln in lines if ln.strip().lower() != "url"]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("input")
    p.add_argument("--config", default="")
    p.add_argument("--fix-csv", default="")
    a = p.parse_args(argv)
    rules = dict(DEFAULT_RULES)
    if a.config:
        with open(a.config) as f:
            rules.update(json.load(f))
    urls = read_urls(a.input)
    failing, report = 0, []
    for u in urls:
        issues = lint_url(u, rules)
        fixed = fix_url(u, rules) if issues else ""
        if issues:
            failing += 1
            print(f"FAIL {u}")
            for kind, field, msg in issues:
                print(f"     [{kind}] {field}: {msg}")
            print(f"     fix: {fixed if fixed else 'needs a human decision (see issues)'}")
        report.append((u, "fail" if issues else "pass", "; ".join(f"{k}:{f}" for k, f, _ in issues), fixed or ""))
    print(f"\n{len(urls)} URLs checked, {failing} failing.")
    if a.fix_csv:
        with open(a.fix_csv, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["url", "status", "issues", "suggested_fix"])
            w.writerows(report)
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())
