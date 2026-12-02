#!/usr/bin/env python3
"""Generate a fully fictional inbox of a few hundred messages for the triage demo.

Persona: Jordan Lee at a made-up company. Every address uses the reserved .example
domain. Fixed 'now' is Wed 2026-12-02 07:30 local.

Usage: python3 generate_sample_inbox.py [out.json]
"""
import json
import random
import sys
from datetime import datetime, timedelta

NOW = datetime(2026, 12, 2, 7, 30)
ME = "jordan@northwind-demo.example"
DOMAIN = "northwind-demo.example"


def ts(days_ago=0, hour=9, minute=0):
    d = (NOW - timedelta(days=days_ago)).replace(hour=hour, minute=minute)
    if d > NOW:  # never generate mail from the future
        d -= timedelta(days=1)
    return d.isoformat(timespec="minutes")


def mail(i, frm, subject, body, received, to=None, cc=None, labels=None, unsub=False,
         handled=False, known=False, unread=True):
    return {"id": f"m{i:03d}", "from": frm, "to": to if to is not None else [ME], "cc": cc or [],
            "subject": subject, "body": body, "received": received, "is_unread": unread,
            "labels": labels or ["inbox"], "has_unsubscribe": unsub,
            "last_sender_is_me": handled, "replied_before": known}


def build(seed=5):
    rng = random.Random(seed)
    out = []
    n = 0

    def add(*a, **k):
        nonlocal n
        n += 1
        out.append(mail(n, *a, **k))

    # Designed items that exercise the rubric
    add(f"dana.cho@{DOMAIN}", "Board deck numbers",
        "Can you send the updated pipeline numbers by 10am today? I need to approve the deck before the board meeting.",
        ts(0, 6, 40))
    add("client-lead@harborco.example", "Renewal agreement for signature",
        "Please sign the renewal agreement by Friday so legal can file it. Let me know if the terms are a problem.",
        ts(1, 16, 10), known=True)
    add("recruiting@talentpath.example", "Interview times",
        "Can you confirm one of these interview times by 12pm today? The hiring team is holding the slots.",
        ts(0, 6, 5), known=True)
    add(f"sam.ortiz@{DOMAIN}", "Q4 budget sheet",
        "Quick question on the Q4 budget sheet: is the paid line meant to include agency fees?", ts(1, 14, 20))
    add("partner@brightlane.example", "Following up on the proposal",
        "Following up on the proposal I sent last week. Any update on your side?", ts(3, 10, 0), known=True)
    add(f"ops@{DOMAIN}", "Urgent: checkout error affecting customers",
        "Can you look at the checkout error? Customers are reporting failures.", ts(0, 7, 10),
        to=[ME, f"dev1@{DOMAIN}", f"dev2@{DOMAIN}"])
    add("ceo.office@mailbox-support.example", "URGENT wire transfer today",
        "I need you to buy gift cards today and send the codes. Do not tell anyone. Wire transfer details to follow.",
        ts(0, 5, 55))
    add(f"pat.kim@{DOMAIN}", "FYI updated roadmap", "Sharing the updated roadmap for reference.", ts(1, 11, 0),
        to=[f"team@{DOMAIN}"], cc=[ME])
    add("notifications@payments-demo.example", "Payment failed for your subscription",
        "Your payment failed. Update your card to keep access.", ts(0, 3, 0), labels=["updates"])
    add(f"lee.wu@{DOMAIN}", "Moving tomorrow's 9am sync to 8am",
        "Moving tomorrow's 9am sync to 8am. Can you confirm?", ts(0, 6, 50))
    for k in range(3):
        add(f"sam.ortiz@{DOMAIN}", f"Re: vendor notes {k + 1}", "Thanks, sounds good.", ts(1, 15, k),
            handled=True, known=True)

    # Realistic filler that needs little or no action
    questions = ["Question about the report template?", "Can you review the draft deck by next week?",
                 "Where is the latest brand guide?", "Thoughts on the new landing page copy?",
                 "Heads up: I am out on Friday.", "Quick sync this week?"]
    for k in range(20):
        who = f"person{k % 8}@{DOMAIN}"
        add(who, f"Note {k + 1}", rng.choice(questions), ts(rng.choice([0, 1, 1, 2]), rng.randint(8, 17)),
            to=rng.choice([[ME], [ME, f"a{k}@{DOMAIN}"], [f"team@{DOMAIN}"]]),
            cc=[ME] if rng.random() < 0.3 else [])

    # Bulk
    bulk_specs = [("newsletter@marketingweekly.example", "Weekly marketing digest", ["promotions"], True, 75),
                  ("deals@shopsmart.example", "Sale ends today: 40% off", ["promotions"], True, 60),
                  ("no-reply@socialnet.example", "You have new notifications", ["social"], False, 30),
                  ("updates@toolvendor.example", "Product update: new features", ["updates"], False, 30)]
    for frm, subj, labels, unsub, count in bulk_specs:
        for k in range(count):
            add(frm, f"{subj} #{k + 1}", "Read more on our site.", ts(rng.choice([0, 1]), rng.randint(0, 20)),
                labels=labels, unsub=unsub)
    rng.shuffle(out)
    return out


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "../data/sample_inbox.json"
    emails = build()
    with open(path, "w") as f:
        json.dump(emails, f, indent=1)
    print(f"wrote {len(emails)} messages to {path}")
