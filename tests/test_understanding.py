"""The strictest rule in the product: only a clear yes writes anything. Pure functions, no database."""
from django.test import SimpleTestCase

from rescue.agent import consent, signals
from rescue.agent.address import merge_line1, parse


def answer(text, goal="reattempt"):
    s = signals.Signals(text)
    return consent.read(s.words_left, goal, (signals.REFUSE, signals.NOT_ORDERED), bool(s.when), bool(s.note))


class ConsentTests(SimpleTestCase):
    def check(self, expected, goal, *texts):
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual(answer(text, goal), expected)

    def test_yes(self):
        self.check(consent.YES, "reattempt", "yes", "Ok 👍", "haan ji bilkul", "हाँ, पक्का", "ஆமா சரிங்க", "seringa", "yes, my mother will be home",
                   "no problem, yes", "bhej do bhai", "yes but call me before coming", "हाँ, पर आने से पहले फ़ोन कर लेना")
        self.check(consent.YES, "rto", "yes", "no, I don't want it", "haan wapas le jao", "ஆமா, வேண்டாம்")

    def test_not_a_yes(self):
        for text in ("ok let me check with my wife", "yes?", "I will confirm later", "haan par kal nahi", "soch ke batata hu", "sahi nahi hai", "theek nahi",
                     "சரி வராது", "யோசிச்சு சொல்றேன்", "ok but not in the evening", "right time is 5?", "can't do", "only if free delivery",
                     "सही है पर मकान नंबर 22", "ok send it to my office"):
            with self.subTest(text=text):
                self.assertNotEqual(answer(text), consent.YES)
        for text in ("no", "don't return it", "sahi nahi rahega return karna, rakh leta hu"):
            with self.subTest(text=text):
                self.assertNotEqual(answer(text, "rto"), consent.YES)


class StopTests(SimpleTestCase):
    def test_all_the_ways_to_say_stop(self):
        for text in ("STOP", "stop please", "Take me off your list", "I do not wish to receive messages", "don't disturb me again", "msg mat karo",
                     "mera number nikaal do list se", "aage se kuch mat bhejna", "मुझे मैसेज न करें", "मैसेज बन्द करो", "மெசேஜ் வரவே கூடாது",
                     "இனிமே எதுவும் அனுப்பாதீங்க", "message anuppaadhinga"):
            with self.subTest(text=text):
                self.assertTrue(signals.wants_to_stop(text))

    def test_what_only_looks_like_stop(self):
        for text in ("stop wasting my time", "I did not get any message", "Don't charge me for shipping and I'll take it", "bus stop ke paas", "near the bus stop",
                     "உங்க மெசேஜ் பார்த்தேன், எனக்கு பார்சல் வேண்டாம்", "kal mat aana", "koi message nahi mila"):
            with self.subTest(text=text):
                self.assertFalse(signals.wants_to_stop(text))


class DeskPromiseTests(SimpleTestCase):
    def test_offers_are_caught_and_refusals_are_not(self):
        for text in ("I will give you 10% discount", "you will get a refund", "delivery is free for you", "आपको छूट मिल जाएगी"):
            self.assertTrue(signals.promises_something(text), text)
        for text in ("We cannot offer a discount", "Your parcel comes tomorrow evening", "Please share the landmark"):
            self.assertFalse(signals.promises_something(text), text)


class AddressCorrectionTests(SimpleTestCase):
    OLD = "Flat 302, Tower B, Green Heights, Baner Road"

    def fixed(self, text):
        found = parse(text, "correction")
        return merge_line1(self.OLD, found.line1, found.house_only) if found.line1 else self.OLD

    def test_the_wrong_number_never_survives(self):
        for text in ("flat 203 not 302", "302 nahi 203 hai", "not 302, 203", "302 ki jagah 203", "flat number is 203", "flat number galat hai, 203 hoga"):
            with self.subTest(text=text):
                self.assertEqual(self.fixed(text).lower(), "flat 203, tower b, green heights, baner road")

    def test_one_part_at_a_time(self):
        self.assertEqual(self.fixed("Tower C"), "Flat 302, Tower C, Green Heights, Baner Road")

    def test_landmark_swap(self):
        self.assertEqual(parse("landmark KFC nahi McDonalds hai", "correction").landmark, "McDonalds")
