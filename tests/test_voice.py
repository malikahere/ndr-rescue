"""Voice calls: what the speech service returns, and what we make of it."""
import json
from unittest import mock

import requests
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from django.urls import reverse

from rescue.models import LlmCall
from rescue.services import voice

from .base import RescueTestCase


def answer(text, language="Hindi", silent=0.01, sure=-0.1, status=200):
    response = requests.Response()
    response.status_code = status
    response._content = json.dumps({"text": text, "language": language, "segments": [{"no_speech_prob": silent, "avg_logprob": sure}]}).encode()
    return response


class TidyTests(SimpleTestCase):
    def test_numbers_look_typed(self):
        for spoken in ("5,60,038", "5 6 0 0 3 8", "5-6-0-0-3-8", "५६००३८", "560 038", "56 00 38"):
            self.assertEqual(voice.tidy(f" pincode {spoken}."), "pincode 560038.")
        for same in ("Flat 302, 4th floor", "9 to 12", "28 December", "12, 14 MG Road"):
            self.assertEqual(voice.tidy(same), same)

    def test_our_own_voice_is_recognised(self):
        ours = "तो हम बुधवार 30 दिसंबर, शाम, 4 से 8 बजे डिलीवर करेंगे। सही है? पक्का करने के लिए हाँ बोलिए।"
        self.assertTrue(voice.is_echo("हम बुधवार 30 दिसंबर शाम 4 से", ours))
        for customer in ("हाँ", "शाम नहीं, सुबह", "बुधवार शाम", "मुझे message मत भेजो"):
            self.assertFalse(voice.is_echo(customer, ours), customer)


class VoiceTurnTests(RescueTestCase):
    def setUp(self):
        super().setUp()
        for context in (self.settings(GROQ_API_KEY="k", VOICE_STT=True), mock.patch.object(voice.http, "post")):
            self.post = context.__enter__() or getattr(self, "post", None)
            self.addCleanup(context.__exit__, None, None, None)
        self.classify = mock.patch("rescue.services.orchestrator.llm.available", return_value=False)
        self.classify.start()
        self.addCleanup(self.classify.stop)

    def say(self, conversation, *answers, seconds=3, **flags):
        self.post.reset_mock()
        self.post.side_effect = list(answers)
        audio = SimpleUploadedFile("turn.wav", b"\0" * int(seconds * 32000))
        response = self.client.post(reverse("call-turn", args=[conversation.pk]), {"audio": audio, **flags})
        conversation.refresh_from_db()
        return response

    def sent(self, call=0):
        return self.post.call_args_list[call].kwargs["data"]

    def test_the_customer_switches_language_and_we_follow(self):
        conversation, _ = self.talk(language="en")
        data = self.say(conversation, answer("मुझे parcel tomorrow evening में चाहिए, please.")).json()
        self.assertEqual((conversation.language, data["voice"]), ("hinglish", "hi-IN"))
        self.assertIn("deliver karenge", data["messages"][-1]["text"])
        self.assertIn("डिलीवर करेंगे", data["messages"][-1]["speech"])
        data = self.say(conversation, answer("Sorry, can you make it Wednesday morning?", "English")).json()
        self.assertEqual((conversation.language, data["voice"]), ("en", "en-IN"))
        data = self.say(conversation, answer("नहीं, परसों शाम को भेज दीजिए")).json()
        self.assertEqual((conversation.language, data["voice"]), ("hi", "hi-IN"))

    def test_language_is_detected_on_long_turns_and_kept_on_short_ones(self):
        conversation, _ = self.talk(language="hi")
        self.say(conversation, answer("कल शाम"), seconds=3)
        self.assertNotIn("language", self.sent())
        self.say(conversation, answer("हाँ।"), seconds=1.5)
        self.assertEqual(self.sent()["language"], "hi")
        self.assertEqual(self.booked(), 1)

    def test_hindi_taken_for_urdu_is_heard_again_as_hindi(self):
        conversation, _ = self.talk(language="hi")
        data = self.say(conversation, answer("مجھے کسی انسان سے بات کرنی ہے", "Urdu"), answer("मुझे किसी इंसान से बात करनी है।")).json()
        self.assertEqual(self.sent(1)["language"], "hi")
        self.assertEqual(data["heard"], "मुझे किसी इंसान से बात करनी है।")
        self.assertTrue(conversation.needs_human)

    def test_haan_before_the_question_is_not_a_yes(self):
        conversation, _ = self.talk("कल शाम को भेज दो", language="hi")
        before = conversation.messages.count()
        for sound in ("हाँ हाँ", "हम्म", "जी", "ठीक है", "हाँ जी, ठीक है।", "Okay.", "yes", "हाँ, भेज दो।", "कल शाम को।"):
            self.assertEqual(self.say(conversation, answer(sound), over=1, unheard=1).json(), {"dropped": "go on"}, sound)
        self.assertEqual((self.booked(), conversation.messages.count()), (0, before))
        self.say(conversation, answer("हाँ"), over=1, unheard=0)  # the question was out: now it counts
        self.assertEqual(self.booked(), 1)

    def test_an_interruption_with_content_is_heard(self):
        conversation, _ = self.talk("tomorrow evening")
        data = self.say(conversation, answer("No, make it Wednesday morning", "English"), over=1, unheard=1).json()
        self.assertIn("Wed 23 Dec", data["messages"][-1]["text"])

    def test_stop_works_even_over_our_voice(self):
        conversation, _ = self.talk(language="hi")
        self.say(conversation, answer("मुझे message मत भेजो।"), over=1, unheard=1)
        self.assertEqual(conversation.status, "opted_out")

    def test_noise_says_nothing(self):
        conversation, _ = self.talk()
        before = conversation.messages.count()
        for ghost in (answer("Thank you.", "English", 0.34), answer("Thank you for watching.", "English"), answer("", "English"),
                      answer("yes", "English", 0.8), answer("yes", "English", sure=-1.4)):
            self.assertEqual(self.say(conversation, ghost).json(), {"dropped": "noise"})
        self.assertEqual(conversation.messages.count(), before)

    def test_second_model_then_the_browser(self):
        conversation, _ = self.talk()
        busy = answer("", status=429)
        self.assertEqual(self.say(conversation, busy, answer("tomorrow evening", "English")).status_code, 200)
        self.assertNotEqual(self.sent(0)["model"], self.sent(1)["model"])
        self.assertEqual(self.say(conversation, busy, requests.Timeout()).status_code, 503)
        with self.settings(GROQ_API_KEY=""):
            self.assertEqual(self.say(conversation).status_code, 503)
            self.assertNotIn('data-stt="1"', self.client.get(reverse("call", args=[conversation.pk])).content.decode())

    def test_only_sound_of_a_sane_size_is_sent(self):
        conversation, _ = self.talk()
        self.assertEqual(self.say(conversation, seconds=40).status_code, 400)
        self.assertEqual(self.client.post(reverse("call-turn", args=[conversation.pk])).status_code, 400)
        self.post.assert_not_called()

    def test_the_audit_shows_the_call_without_personal_data(self):
        conversation, _ = self.talk(reason="ADDRESS_ISSUE")
        self.say(conversation, answer("My number is 98765 43210, pincode 560038", "English"))
        record = LlmCall.objects.latest("id")
        self.assertEqual(record.prompt, "[voice, 3.0 seconds]")
        self.assertNotRegex(record.response, r"\d{5}")
