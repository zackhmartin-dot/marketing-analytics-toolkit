import json
import os
import sys
import unittest
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "inbox"))

import generate_sample_inbox as gen  # noqa: E402
import inbox_triage as it  # noqa: E402

NOW = datetime(2026, 12, 2, 7, 30)  # a Wednesday
CFG = {"me": ["me@x.example"], "own_domain": "x.example",
       "vips": ["boss@x.example", "bigclient.example"], "never_urgent": ["noise@x.example"]}


def mail(**kw):
    base = {"id": "1", "from": "pal@other.example", "to": ["me@x.example"], "cc": [],
            "subject": "Hello", "body": "", "received": "2026-12-02T06:00", "is_unread": True,
            "labels": ["inbox"], "has_unsubscribe": False, "last_sender_is_me": False,
            "replied_before": False}
    base.update(kw)
    return base


class TestDeadlines(unittest.TestCase):
    def d(self, text):
        return it.extract_deadline(text, NOW)

    def test_eod_is_today_five_pm(self):
        dt, kind, _ = self.d("need this by EOD")
        self.assertEqual(dt, datetime(2026, 12, 2, 17, 0))
        self.assertEqual(kind, "stated")

    def test_by_clock_time(self):
        self.assertEqual(self.d("please send by 10am")[0], datetime(2026, 12, 2, 10, 0))

    def test_by_clock_time_with_tomorrow(self):
        self.assertEqual(self.d("send it by 3pm tomorrow")[0], datetime(2026, 12, 3, 15, 0))

    def test_weekday(self):
        self.assertEqual(self.d("due by friday")[0], datetime(2026, 12, 4, 17, 0))

    def test_same_weekday_means_today(self):
        self.assertEqual(self.d("by wednesday")[0], datetime(2026, 12, 2, 17, 0))

    def test_bare_on_weekday_is_not_a_deadline(self):
        self.assertEqual(self.d("I am out on Friday")[1], "none")

    def test_tomorrow_morning(self):
        self.assertEqual(self.d("tomorrow morning works")[0], datetime(2026, 12, 3, 9, 0))

    def test_tomorrows_meeting_time(self):
        self.assertEqual(self.d("moving tomorrow's 9am sync")[0], datetime(2026, 12, 3, 9, 0))

    def test_month_day(self):
        self.assertEqual(self.d("deadline is Dec 4")[0], datetime(2026, 12, 4, 17, 0))

    def test_urgent_word_has_no_date(self):
        dt, kind, _ = self.d("this is urgent")
        self.assertIsNone(dt)
        self.assertEqual(kind, "urgent_word")

    def test_earliest_deadline_wins(self):
        self.assertEqual(self.d("by friday, but ideally by 10am today")[0], datetime(2026, 12, 2, 10, 0))

    def test_none(self):
        self.assertEqual(self.d("thanks for the update")[1], "none")


class TestTimePoints(unittest.TestCase):
    def pts(self, hours):
        from datetime import timedelta
        return it.time_points(NOW + timedelta(hours=hours), "stated", NOW)

    def test_bands(self):
        self.assertEqual(self.pts(-3), 35)
        self.assertEqual(self.pts(8), 35)
        self.assertEqual(self.pts(20), 30)
        self.assertEqual(self.pts(40), 22)
        self.assertEqual(self.pts(100), 12)
        self.assertEqual(self.pts(400), 5)

    def test_urgent_word_is_partial(self):
        self.assertEqual(it.time_points(None, "urgent_word", NOW), 20)
        self.assertEqual(it.time_points(None, "none", NOW), 0)


class TestClassification(unittest.TestCase):
    def c(self, **kw):
        return it.classify(mail(**kw), CFG, NOW)[0]

    def test_handled_when_you_replied_last(self):
        self.assertEqual(self.c(last_sender_is_me=True), "handled")

    def test_promotions_label_is_bulk(self):
        self.assertEqual(self.c(labels=["CATEGORY_PROMOTIONS"]), "bulk")

    def test_no_reply_sender_is_bulk(self):
        self.assertEqual(self.c(**{"from": "no-reply@shop.example"}), "bulk")

    def test_unsubscribe_header_is_bulk(self):
        self.assertEqual(self.c(has_unsubscribe=True), "bulk")

    def test_never_urgent_sender(self):
        self.assertEqual(self.c(**{"from": "noise@x.example"}), "bulk")

    def test_automated_but_important(self):
        self.assertEqual(self.c(**{"from": "notifications@pay.example"}, subject="Payment failed",
                                body="Your payment failed."), "automated_important")

    def test_phishing_from_unknown(self):
        self.assertEqual(self.c(subject="URGENT", body="buy gift cards today"), "phishing")

    def test_same_words_from_known_sender_not_phishing(self):
        self.assertEqual(self.c(**{"from": "boss@x.example"}, subject="URGENT",
                                body="buy gift cards today for the offsite"), "candidate")

    def test_normal_mail_is_candidate(self):
        self.assertEqual(self.c(body="can you review this?"), "candidate")


class TestScoring(unittest.TestCase):
    def s(self, **kw):
        return it.score(mail(**kw), CFG, NOW)

    def test_components_sum_to_total_and_cap(self):
        r = self.s(**{"from": "boss@x.example"}, body="urgent: can you approve the contract by 9am? board waiting on you")
        self.assertEqual(sum(c[1] for c in r["components"]), r["score"])
        self.assertLessEqual(r["score"], 100)

    def test_sole_recipient_beats_cc(self):
        direct = self.s(body="can you review?")
        cc = self.s(to=["other@x.example"], cc=["me@x.example"], body="can you review?")
        self.assertGreater(direct["score"], cc["score"])

    def test_vip_outranks_unknown(self):
        vip = self.s(**{"from": "boss@x.example"}, body="can you review?")
        unk = self.s(body="can you review?")
        self.assertGreater(vip["score"], unk["score"])

    def test_deadline_outranks_no_deadline(self):
        a = self.s(body="can you review by 10am?")
        b = self.s(body="can you review?")
        self.assertGreater(a["score"], b["score"])

    def test_stakes_cap(self):
        r = self.s(body="contract interview customer legal approve board")
        stakes = [c for c in r["components"] if c[0] == "Stakes"][0][1]
        self.assertEqual(stakes, 25)

    def test_nudge_and_age_add_waiting_points(self):
        r = self.s(received="2026-11-27T09:00", body="following up on this")
        wait = [c for c in r["components"] if c[0] == "Waiting"][0][1]
        self.assertEqual(wait, 10)

    def test_urgent_word_is_labeled_inferred(self):
        r = self.s(body="this is urgent, can you look?")
        why = [c for c in r["components"] if c[0] == "Time sensitivity"][0][2]
        self.assertIn("inferred", why)

    def test_tiers(self):
        self.assertEqual(it.tier(70), "REPLY FIRST")
        self.assertEqual(it.tier(69), "REPLY TODAY")
        self.assertEqual(it.tier(45), "REPLY TODAY")
        self.assertEqual(it.tier(44), "THIS WEEK")
        self.assertEqual(it.tier(19), "FYI")


class TestRanking(unittest.TestCase):
    def test_tie_break_is_older_message_first(self):
        a = mail(id="a", body="can you review by friday", received="2026-12-02T06:00")
        b = mail(id="b", body="can you review by friday", received="2026-12-02T05:00")
        res = it.triage([a, b], CFG, NOW)["ranked"]
        self.assertEqual(res[0]["score"], res[1]["score"])
        self.assertEqual([r["id"] for r in res], ["b", "a"])

    def test_full_tie_falls_back_to_id(self):
        a = mail(id="z", body="can you review by friday")
        b = mail(id="y", body="can you review by friday")
        res = it.triage([a, b], CFG, NOW)["ranked"]
        self.assertEqual([r["id"] for r in res], ["y", "z"])

    def test_deterministic(self):
        emails = gen.build()
        a = [r["id"] for r in it.triage(emails, CFG, NOW)["ranked"]]
        b = [r["id"] for r in it.triage(list(reversed(emails)), CFG, NOW)["ranked"]]
        self.assertEqual(a, b)


class TestSampleInbox(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.emails = gen.build()
        cfg = {"me": [gen.ME], "own_domain": gen.DOMAIN,
               "vips": [f"dana.cho@{gen.DOMAIN}", "harborco.example"], "never_urgent": []}
        cls.res = it.triage(cls.emails, cfg, gen.NOW)

    def test_volume_is_hundreds(self):
        self.assertGreaterEqual(len(self.emails), 200)

    def test_no_mail_from_the_future(self):
        for e in self.emails:
            self.assertLessEqual(datetime.fromisoformat(e["received"]), gen.NOW)

    def test_bulk_is_filtered_and_list_is_short(self):
        self.assertGreater(sum(self.res["bulk"].values()), 150)
        self.assertLess(len(self.res["ranked"]), 40)

    def test_accounting_adds_up(self):
        r = self.res
        total = (r["handled"] + sum(r["bulk"].values()) + len(r["ranked"])
                 + len(r["phishing"]) + len(r["automated_important"]))
        self.assertEqual(total, r["scanned"])

    def test_manager_request_is_first(self):
        top = self.res["ranked"][0]
        self.assertIn("Board deck", top["subject"])
        self.assertEqual(top["tier"], "REPLY FIRST")

    def test_scam_is_held_out_of_ranking(self):
        self.assertEqual(len(self.res["phishing"]), 1)
        self.assertFalse(any("wire transfer" in r["subject"].lower() for r in self.res["ranked"]))

    def test_failed_payment_is_surfaced(self):
        self.assertEqual(len(self.res["automated_important"]), 1)

    def test_render_mentions_counts_and_reasons(self):
        text = it.render(self.res, gen.NOW, 10)
        self.assertIn("Scanned: ", text)
        self.assertIn("VERIFY BEFORE ACTING", text)
        self.assertIn("(stated:", text)


if __name__ == "__main__":
    unittest.main()
