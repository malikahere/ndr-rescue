"""The day and time buttons in the chat: they offer only what can be booked, and every tap is understood."""
from datetime import timedelta

from django.urls import reverse

from rescue import clock
from rescue.agent import language, picker, schedule
from rescue.agent.signals import Signals
from rescue.models import BrandConfig, Conversation
from rescue.services import orchestrator
from rescue.simulation.scoring import MONDAY

from .base import RescueTestCase

LANGUAGES = ("en", "hinglish", "hi", "ta")


class PickerTests(RescueTestCase):
    def options(self, conversation, text=None):
        url = reverse("chat-messages", args=[conversation.pk])
        return (self.client.post(url, {"text": text}) if text else self.client.get(url)).json()["options"]

    def times(self, options):
        return {d["date"]: [t["slot"] for t in d["times"]] for d in options["days"]}

    def test_every_tap_is_read_back_as_the_same_day_and_time(self):
        """A year of days (month ends, New Year, February), four languages, whatever we asked before."""
        for n in range(365):
            with clock.freeze(MONDAY + timedelta(days=n)):
                for day in schedule.open_days():
                    for slot in schedule.SLOTS if n < 14 else ("evening",):  # each time of day once is enough
                        if schedule.problem_with(day, slot):
                            continue
                        for lang in LANGUAGES:
                            text = picker.message(day, slot, lang)
                            self.assertEqual(language.detect(text, lang), lang, text)
                            for asked in ("", "day", "slot", "correction") if n < 14 else ("day",):
                                s = Signals(text, asked)
                                self.assertEqual((s.when.day, s.when.slot), (day, slot), f"{text} asked={asked}")
                                self.assertFalse(s.address or s.stop or s.refuse or s.human or s.yes or s.no, text)

    def test_a_tap_still_needs_a_yes(self):
        for lang in LANGUAGES:
            conversation, _ = self.talk(awb=f"DLV{lang}", language=lang)
            day = self.options(conversation)["days"][-1]
            self.assertIsNone(self.options(conversation, day["times"][-1]["send"]))  # now it waits for a yes
            self.assertEqual(self.booked(f"DLV{lang}"), 0)
            orchestrator.receive(conversation.pk, {"en": "yes", "hinglish": "haan", "hi": "हाँ", "ta": "ஆம்"}[lang])
            self.assertEqual(self.state(f"DLV{lang}")["next_attempt"], {"date": day["date"], "slot": "evening"})

    def test_saying_no_brings_the_options_back(self):
        conversation, _ = self.talk("tomorrow evening")
        self.assertIsNone(self.options(conversation))
        self.assertTrue(self.options(conversation, "no"))

    def test_a_day_without_a_time_is_already_chosen(self):
        conversation, _ = self.talk("tomorrow")
        self.assertEqual(self.options(conversation)["chosen"], (clock.ist_today() + timedelta(days=1)).isoformat())

    def test_only_bookable_days_and_times_are_offered(self):
        conversation, _ = self.talk()
        with clock.freeze(MONDAY.replace(hour=0) + timedelta(days=4, hours=13)):  # Friday, after the morning slot
            today = clock.ist_today()
            offered = self.times(self.options(conversation))
            self.assertEqual(list(offered), [(today + timedelta(days=n)).isoformat() for n in (0, 1, 3)])  # no Sunday
            self.assertNotIn("morning", offered[today.isoformat()])
            self.assertEqual(len(offered[(today + timedelta(days=1)).isoformat()]), 3)

    def test_it_waits_until_the_address_is_done(self):
        conversation, _ = self.talk(reason="ADDRESS_ISSUE")
        self.assertIsNone(self.options(conversation))
        self.assertIsNone(self.options(conversation, "Flat 302, Shanti Apartments, MG Road, near SBI ATM, 560038"))
        self.assertTrue(self.options(conversation, "yes"))  # saved, and "which day?"

    def test_no_options_when_the_agent_cannot_book(self):
        conversation, _ = self.talk()
        config = BrandConfig.for_shipment(conversation.shipment)
        config.allowed_actions = [a for a in config.allowed_actions if a != "reattempt"]
        config.save()
        self.assertIsNone(self.options(conversation))

    def test_no_options_after_stop(self):
        conversation, _ = self.talk("STOP")
        self.assertEqual(conversation.status, Conversation.OPTED_OUT)
        self.assertIsNone(self.options(conversation))
