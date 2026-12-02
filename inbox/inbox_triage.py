#!/usr/bin/env python3
"""Reference implementation of the daily-inbox-triage rubric.

Reads a JSON list of emails, filters bulk and already-handled mail, scores the rest
0-100 on five factors, and prints a ranked morning briefing with the reasons.

Factors (max): time sensitivity 35, stakes 25, sender 15, directness 15, waiting 10.
Tiers (defaults): Reply first >= 70, Reply today 45-69, This week 20-44, FYI < 20.

This is keyword-based and deliberately simple, so the ranking is transparent and
testable. A language model reading the same mail will understand context better
(for example, "today" in a thank-you note is not a deadline). Use this as a
reference and a test oracle, not as a replacement for reading the mail.

Email fields: id, from, to[], cc[], subject, body, received (ISO, local time),
is_unread, labels[], has_unsubscribe, last_sender_is_me, replied_before.

Usage:
  python3 inbox_triage.py emails.json --me you@x.com --own-domain x.com \
      --vip boss@x.com --now 2026-12-02T07:30 --top 15
"""
import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime, timedelta

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}

URGENT_WORD = re.compile(r"\b(asap|urgent|immediately|right away|as soon as possible)\b")
NUDGE = re.compile(r"\b(following up|follow up|follow-up|bumping|bump|reminder|second request|still waiting|any update|circling back)\b")
ASK = re.compile(r"\b(can you|could you|would you|please|need you to|need your|let me know|approve|confirm|send me|review|sign)\b")
STAKES = {
    "money": re.compile(r"\b(invoice|payment|contract|budget|refund|billing|pricing|quote)\b"),
    "people": re.compile(r"\b(interview|offer|candidate|hiring|recruiter|reference check)\b"),
    "customer": re.compile(r"\b(customer|customers|client|prospect|renewal|outage|incident|proposal)\b"),
    "legal": re.compile(r"\b(legal|compliance|agreement|signature|sign|nda|terms)\b"),
    "blocking": re.compile(r"\b(blocked|blocking|waiting on you|need your approval|approve|unblock|sign-off|sign off)\b"),
    "exec": re.compile(r"\b(board|ceo|cfo|investor|investors|leadership team)\b"),
}
BULK_LABELS = {"promotions", "social", "updates", "forums"}
BULK_SENDER = re.compile(r"^(no-?reply|do-?not-?reply|notifications?|newsletter|mailer|updates?|digest|marketing|news|alerts?)$")
AUTOMATED_IMPORTANT = re.compile(
    r"(payment failed|payment declined|invoice .{0,15}(overdue|past due)|security alert|unusual sign-?in|your account (has been )?(locked|suspended))")
RISKY_ASK = re.compile(
    r"(gift ?cards?|wire transfer|verify your (account|identity)|confirm your password|reset your password|bank (details|account)|bitcoin|crypto|payment details|update your billing)")


def parse_time(s):
    return datetime.fromisoformat(s)


def _at(day, hour, minute=0):
    return day.replace(hour=hour, minute=minute, second=0, microsecond=0)


def _to_24h(h, m, ap):
    h = int(h) % 12 + (12 if ap == "pm" else 0)
    return h, int(m or 0)


def extract_deadline(text, now):
    """Return (deadline or None, kind, phrase). kind: stated, urgent_word, or none.
    The earliest stated deadline wins."""
    t = text.lower()
    found = []  # (datetime, phrase)

    for m in re.finditer(r"\btomorrow(?:'s)?\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", t):
        h, mi = _to_24h(m.group(1), m.group(2), m.group(3))
        found.append((_at(now + timedelta(days=1), h, mi), m.group(0)))
    tomorrow_present = "tomorrow" in t
    for m in re.finditer(r"\bby (\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", t):
        h, mi = _to_24h(m.group(1), m.group(2), m.group(3))
        day = now + timedelta(days=1) if tomorrow_present else now
        found.append((_at(day, h, mi), m.group(0)))
    for m in re.finditer(r"\b(today|eod|end of day|end of the day|close of business|cob)\b", t):
        found.append((_at(now, 17), m.group(0)))
    for m in re.finditer(r"\btonight\b", t):
        found.append((_at(now, 20), m.group(0)))
    for m in re.finditer(r"\btomorrow( morning)?\b", t):
        found.append((_at(now + timedelta(days=1), 9 if m.group(1) else 17), m.group(0)))
    for m in re.finditer(r"\b(by|before|until|due)\s+(" + "|".join(WEEKDAYS) + r")\b", t):
        target = WEEKDAYS.index(m.group(2))
        ahead = (target - now.weekday()) % 7
        found.append((_at(now + timedelta(days=ahead), 17), m.group(0)))
    for m in re.finditer(r"\b(end of (the )?week|this week)\b", t):
        found.append((_at(now + timedelta(days=(4 - now.weekday()) % 7), 17), m.group(0)))
    for m in re.finditer(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.? (\d{1,2})\b", t):
        try:
            d = datetime(now.year, MONTHS[m.group(1)[:3]], int(m.group(2)))
            if d < now - timedelta(days=30):
                d = d.replace(year=now.year + 1)
            found.append((_at(d, 17), m.group(0)))
        except ValueError:
            pass
    for m in re.finditer(r"\b(\d{1,2})/(\d{1,2})\b", t):
        try:
            d = datetime(now.year, int(m.group(1)), int(m.group(2)))
            found.append((_at(d, 17), m.group(0)))
        except ValueError:
            pass

    if found:
        dt, phrase = min(found, key=lambda x: x[0])
        return dt, "stated", phrase
    m = URGENT_WORD.search(t)
    if m:
        return None, "urgent_word", m.group(0)
    return None, "none", ""


def time_points(deadline, kind, now):
    if kind == "urgent_word":
        return 20
    if deadline is None:
        return 0
    hours = (deadline - now).total_seconds() / 3600
    if hours <= 8:  # the rest of a working morning, since this is read at the start of the day
        return 35
    if hours <= 24:
        return 30
    if hours <= 48:
        return 22
    if hours <= 168:
        return 12
    return 5


def domain(addr):
    return addr.split("@")[-1].lower()


def sender_is(addr, rules):
    a = addr.lower()
    return any(a == r.lower() or domain(a) == r.lower() for r in rules)


def classify(e, cfg, now):
    """Return one of: handled, phishing, bulk, automated_important, candidate (and a reason)."""
    if e.get("last_sender_is_me"):
        return "handled", "you replied last"
    text = f"{e['subject']} {e['body']}".lower()
    sender = e["from"].lower()
    known = e.get("replied_before") or sender_is(sender, cfg["vips"]) or domain(sender) == cfg["own_domain"].lower()
    _, kind, _ = extract_deadline(text, now)
    if RISKY_ASK.search(text) and (kind != "none") and not known:
        return "phishing", "urgency plus a request for money or credentials from an unknown sender"
    if sender_is(sender, cfg["never_urgent"]):
        return "bulk", "marked never urgent"
    labels = {l.lower().replace("category_", "") for l in e.get("labels", [])}
    local = sender.split("@")[0]
    reason = None
    for l in sorted(labels & BULK_LABELS):
        reason = l
        break
    if reason is None and e.get("has_unsubscribe"):
        reason = "unsubscribe-list"
    if reason is None and BULK_SENDER.match(local):
        reason = "automated sender"
    if reason is not None:
        if AUTOMATED_IMPORTANT.search(text):
            return "automated_important", reason
        return "bulk", reason
    return "candidate", ""


def score(e, cfg, now):
    text = f"{e['subject']} {e['body']}".lower()
    sender = e["from"].lower()
    parts = []

    deadline, kind, phrase = extract_deadline(text, now)
    tp = time_points(deadline, kind, now)
    if tp:
        if kind == "urgent_word":
            parts.append(("Time sensitivity", tp, f"urgent wording ('{phrase}'), no date given (inferred)"))
        else:
            parts.append(("Time sensitivity", tp, f"deadline {deadline:%a %b %d %H:%M} (stated: '{phrase}')"))

    groups = [g for g, rx in STAKES.items() if rx.search(text)]
    sp = min(9 * len(groups), 25)
    if sp:
        parts.append(("Stakes", sp, "mentions " + ", ".join(groups)))

    if sender_is(sender, cfg["vips"]):
        snd, why = 15, "VIP sender"
    elif e.get("replied_before"):
        snd, why = 8, "known contact you have written to"
    elif domain(sender) == cfg["own_domain"].lower():
        snd, why = 6, "colleague"
    else:
        snd, why = 2, "unknown sender"
    parts.append(("Sender", snd, why))

    me = {m.lower() for m in cfg["me"]}
    to = [a.lower() for a in e.get("to", [])]
    cc = [a.lower() for a in e.get("cc", [])]
    if me & set(to):
        d_pts, d_why = (8, "you are the only recipient") if len(to) == 1 else (
            (5, f"one of {len(to)} recipients") if len(to) <= 3 else (3, f"one of {len(to)} recipients"))
    elif me & set(cc):
        d_pts, d_why = 2, "you are cc'd"
    else:
        d_pts, d_why = 0, "not addressed to you directly"
    if ASK.search(text):
        d_pts, d_why = d_pts + 7, d_why + ", with a direct request"
    elif "?" in text:
        d_pts, d_why = d_pts + 4, d_why + ", with a question"
    parts.append(("Directness", d_pts, d_why))

    received = parse_time(e["received"])
    days = max(int((now - received).total_seconds() // 86400), 0)
    wp = min(days * 2, 6) + (4 if NUDGE.search(text) else 0)
    wp = min(wp, 10)
    if wp:
        bits = []
        if days:
            bits.append(f"waiting {days} day(s)")
        if NUDGE.search(text):
            bits.append("sender is nudging")
        parts.append(("Waiting", wp, ", ".join(bits)))

    total = sum(p[1] for p in parts)
    return {"id": e["id"], "from": e["from"], "subject": e["subject"], "received": received,
            "deadline": deadline, "kind": kind, "components": parts, "score": total,
            "tier": tier(total)}


def tier(total):
    if total >= 70:
        return "REPLY FIRST"
    if total >= 45:
        return "REPLY TODAY"
    if total >= 20:
        return "THIS WEEK"
    return "FYI"


def triage(emails, cfg, now):
    out = {"scanned": len(emails), "handled": 0, "bulk": Counter(), "ranked": [],
           "phishing": [], "automated_important": []}
    for e in emails:
        cls, reason = classify(e, cfg, now)
        if cls == "handled":
            out["handled"] += 1
        elif cls == "bulk":
            out["bulk"][reason] += 1
        elif cls == "phishing":
            out["phishing"].append((e, reason))
        elif cls == "automated_important":
            out["automated_important"].append(e)
        else:
            out["ranked"].append(score(e, cfg, now))
    far = datetime.max
    out["ranked"].sort(key=lambda r: (-r["score"], r["deadline"] or far, r["received"], r["id"]))
    return out


def render(result, now, top=15):
    lines = [f"Morning briefing, {now:%A %B %d, %Y}", ""]
    b = sum(result["bulk"].values())
    lines.append(f"Scanned: {result['scanned']}. Already handled: {result['handled']}. "
                 f"Bulk: {b} ({', '.join(f'{k} {v}' for k, v in result['bulk'].most_common())}). "
                 f"Candidates ranked: {len(result['ranked'])}.")
    lines.append("")
    shown = result["ranked"][:top]
    for t in ["REPLY FIRST", "REPLY TODAY", "THIS WEEK"]:
        items = [r for r in shown if r["tier"] == t]
        if not items:
            continue
        lines += [t, ""]
        for r in items:
            n = shown.index(r) + 1
            lines.append(f"{n}. {r['from']} | {r['subject']} | received {r['received']:%a %H:%M} | score {r['score']}")
            for label, pts, why in sorted(r["components"], key=lambda c: -c[1]):
                lines.append(f"     +{pts} {label}: {why}")
            lines.append("")
    fyi = [r for r in result["ranked"] if r["tier"] == "FYI"]
    rest = [r for r in result["ranked"][top:] if r["tier"] != "FYI"]
    if rest:
        lines.append(f"Not shown (below top {top}): {len(rest)} lower-priority items.")
    if result["phishing"]:
        lines += ["", "VERIFY BEFORE ACTING (possible scams, not ranked)"]
        for e, why in result["phishing"]:
            lines.append(f"  - {e['from']} | {e['subject']} ({why})")
    if result["automated_important"]:
        lines += ["", "AUTOMATED BUT POSSIBLY IMPORTANT"]
        for e in result["automated_important"]:
            lines.append(f"  - {e['from']} | {e['subject']}")
    lines += ["", f"FYI items: {len(fyi)}"]
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("emails")
    p.add_argument("--me", action="append", required=True)
    p.add_argument("--own-domain", required=True)
    p.add_argument("--vip", action="append", default=[])
    p.add_argument("--never-urgent", action="append", default=[])
    p.add_argument("--now", required=True, help="local time, ISO format, e.g. 2026-12-02T07:30")
    p.add_argument("--top", type=int, default=15)
    a = p.parse_args(argv)
    try:
        with open(a.emails) as f:
            emails = json.load(f)
        now = parse_time(a.now)
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    cfg = {"me": a.me, "own_domain": a.own_domain, "vips": a.vip, "never_urgent": a.never_urgent}
    print(render(triage(emails, cfg, now), now, a.top))
    return 0


if __name__ == "__main__":
    sys.exit(main())
