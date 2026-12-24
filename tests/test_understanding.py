"""The strictest rule in the product: only a clear yes writes anything. Pure functions, no database."""
from django.test import SimpleTestCase

from rescue.agent import consent, schedule, signals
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


class LearnedFromTheHoldoutTests(SimpleTestCase):
    """The patterns behind the misses on conversations the agent had never seen, in new words."""

    def test_how_the_last_attempt_ended_is_not_a_refusal(self):
        for text in ("parcel wapas chala gaya kyunki change nahi tha, UPI se kar do", "COD nahi chahiye, prepaid kar do", "पार्सल वापस चला गया, ऑनलाइन कर दो", "கேஷ் ஆன் டெலிவரி வேணாம், ப்ரீபெய்டு பண்ணுங்க"):
            with self.subTest(text=text):
                s = signals.Signals(text)
                self.assertTrue(s.pay_online and not s.refuse)
        for text in ("wapas bhej do", "return kar do", "வேண்டாம், திருப்பி அனுப்புங்க"):
            self.assertTrue(signals.Signals(text).refuse, text)

    def test_the_day_after_the_one_just_named(self):
        today = schedule.ist_now().date()
        for text in ("kal main bahar hoon, uske agle din le aana", "आज नहीं और कल भी बाहर हूँ, उसके अगले दिन", "busy tomorrow, come the next day"):
            with self.subTest(text=text):
                self.assertEqual((schedule.read(text).day - today).days, 2)
        self.assertEqual((schedule.read("come tomorrow, the next day I am travelling").day - today).days, 1)

    def test_a_bare_range_is_a_time_only_when_we_asked(self):
        self.assertEqual(schedule.read("2 to 4 works", time_asked=True).slot, "afternoon")
        self.assertIsNone(schedule.read("2 to 4 works").slot)

    def test_nobody_called_me_is_not_a_request_for_a_person(self):
        self.assertFalse(signals.Signals("your guy did not even call me, bring it tomorrow").human)
        self.assertTrue(signals.Signals("please call me").human)

    def test_chat_around_an_address_stays_out_of_it(self):
        for text, line1, landmark in (
            ("wait, house no is 61 not 16", "61", ""), ("Ruko, 19 number, Shanti Nagar likh do", "19, Shanti Nagar", ""),
            ("aap log galat gali me pahunch gaye, B-7 Rani Bagh, near Metro pillar 40", "B-7 Rani Bagh", "Metro pillar 40"),
            ("मकान 5, राम नगर, लैंडमार्क में शिव मंदिर लिख दो", "मकान 5, राम नगर", "शिव मंदिर"),
            ("Suresh Rao. Flat 9, MG Road", "Flat 9, MG Road", ""), ("my hostel is opposite City Mall", "", "City Mall"),
        ):
            with self.subTest(text=text):
                found = parse(text, "correction")
                self.assertEqual((found.line1, found.landmark), (line1, landmark))

