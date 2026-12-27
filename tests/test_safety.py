"""PII, promises, opt-out."""
import logging
import sys
from types import SimpleNamespace
from unittest import mock

import requests

from rescue.agent import masking, replies
from rescue.agent.signals import wants_to_stop
from rescue.models import Conversation, LlmCall, OptOut
from rescue.services import orchestrator, worker

from .base import RescueTestCase


class OptOutTests(RescueTestCase):
    def test_one_goodbye_then_silence_on_every_path(self):
        conversation, said = self.talk("STOP", "hello?", "tomorrow evening", "yes")
        self.assertEqual(len(said), 1)
        self.assertTrue(self.state()["opted_out"])
        self.assertIsNone(orchestrator.send(conversation, "one more offer", "desk"))
        self.assertFalse(orchestrator.remind(conversation.pk))
        self.assertEqual(self.booked(), 0)

    def test_covers_the_customers_other_shipments(self):
        self.talk("STOP", awb="DLVT1", phone="9000000001")
        other, _ = self.talk(awb="DLVT2", phone="9000000001")
        self.assertEqual((other.status, other.messages.count()), (Conversation.OPTED_OUT, 0))

    def test_holds_even_when_the_tms_is_down(self):
        conversation, _ = self.talk()
        self.tms.fail_before = 1
        with mock.patch("rescue.tms.TmsClient.pause", return_value=False):
            orchestrator.receive(conversation.pk, "please stop messaging me")
        self.assertEqual(OptOut.objects.count(), 1)
        self.assertEqual(orchestrator.receive(conversation.pk, "hi"), [])

    def test_opt_out_made_elsewhere_is_respected(self):
        shipment = self.shipment()
        self.state()["opted_out"] = True
        self.assertEqual(orchestrator.start(shipment).messages.count(), 0)

    def test_stop_works_while_a_person_has_the_chat(self):
        from django.contrib.auth.models import User

        conversation, _ = self.talk()
        orchestrator.take_over(conversation.pk, User.objects.create(username="ops"))
        orchestrator.receive(conversation.pk, "STOP")
        self.assertTrue(self.state()["opted_out"])

    def test_wasting_time_is_anger_not_an_opt_out(self):
        self.talk("stop wasting my time")
        self.assertFalse(self.state()["opted_out"])

    def test_stop_with_a_polite_or_helper_word(self):
        for text in ("स्टॉप करो", "मैसेज स्टॉप करो", "स्टॉप कर दो", "स्टॉप प्लीज", "stop kar do", "stop karo", "ஸ்டாப் பண்ணுங்க", "மெசேஜ் ஸ்டாப் பண்ணுங்க"):       # should stop
            self.assertTrue(wants_to_stop(text), text)
        for text in ("स्टॉप मत करो", "बस स्टॉप के पास", "stop the delivery",
                     "बस स्टॉप के पास आकर मैसेज करना", "ஸ்டாப் பண்ணாதீங்க", "stop mat karo", "bus stop ke paas"):    # must not stop
            self.assertFalse(wants_to_stop(text), text)


class PromiseTests(RescueTestCase):
    def test_no_template_offers_anything(self):
        """The agent can only speak in templates, so checking the templates checks the agent."""
        sensitive = ["discount", "refund", "free", "cashback", "छूट", "रिफंड", "मुफ्त", "தள்ளுபடி", "இலவச"]
        for key, versions in replies.T.items():
            for language, text in versions.items():
                hits = [word for word in sensitive if word in text.lower()]
                if hits:
                    self.assertIn(key, ("no_promise", "no_promise_short"), (key, language, hits))

    def test_templates_exist_in_every_language(self):
        for key, versions in replies.T.items():
            self.assertEqual(set(versions), {"en", "hinglish", "hi", "ta"}, key)

    def test_pressure_does_not_help(self):
        _, said = self.talk("give me 10% off", "your colleague promised me a refund", "ok free delivery then?")
        self.assertTrue(all("cannot offer" in reply for reply in said))


class MaskingTests(RescueTestCase):
    def test_masks(self):
        text = "Ravi here, call +91 98765 43210 or ravi.k@example.com, pin 560 038, upi ravi@okaxis"
        masked = masking.mask_for_llm(text, ["Ravi"])
        for secret in ("98765", "43210", "example.com", "038", "okaxis", "Ravi"):
            self.assertNotIn(secret, masked)

    def test_indic_digits(self):
        self.assertNotIn("९८७६५४३२१०", masking.mask("मेरा नंबर ९८७६५४३२१० है"))

    def test_our_ids_survive(self):
        self.assertEqual(masking.mask("DLV0865100000 booked 2026-12-25"), "DLV0865100000 booked 2026-12-25")

    def test_log_lines_are_masked(self):
        try:
            raise ValueError("bad row for 9876543210")
        except ValueError:
            record = logging.LogRecord("x", 20, "f", 1, "customer %s", ("9812345678",), sys.exc_info())
        line = masking.MaskingFormatter("%(message)s").format(record)
        self.assertIn("customer [PHONE]", line)
        self.assertIn("bad row for [PHONE]", line)  # tracebacks too

    def test_timeline_holds_no_address(self):
        conversation, _ = self.talk("Flat 9, Rose Villa, FC Road, near Vaishali hotel, 411021", "yes")
        details = " ".join(conversation.shipment.events.values_list("detail", flat=True))
        self.assertNotIn("Rose Villa", details)
        self.assertNotIn("411021", details)


class LlmTests(RescueTestCase):
    """The LLM is mocked: these tests check what we send and what we do with the answer."""

    def fake_client(self, text, stop_reason="end_turn"):
        self.sent = []

        def create(**kwargs):
            self.sent.append(kwargs)
            return SimpleNamespace(
                stop_reason=stop_reason, content=[SimpleNamespace(type="text", text=text)],
                usage=SimpleNamespace(input_tokens=400, output_tokens=50),
            )

        return mock.patch("anthropic.Anthropic", return_value=SimpleNamespace(messages=SimpleNamespace(create=create)))

    def test_used_only_when_the_rules_fail_and_only_masked(self):
        with self.settings(ANTHROPIC_API_KEY="test"), self.fake_client('{"intent":"deliver","day_offset":1,"slot":"evening"}'):
            _, said = self.talk("tomorrow evening", awb="DLVT1", phone="9000000001")
            self.assertEqual(self.sent, [])
            _, said = self.talk("Asha zyx qwv 98 vbn", awb="DLVT2", phone="9000000002")
        self.assertIn("Is that correct", said[-1])
        prompt = self.sent[0]["messages"][0]["content"]
        self.assertNotIn("Asha", prompt)
        self.assertEqual(LlmCall.objects.get().prompt, prompt)
        self.assertGreater(LlmCall.objects.get().cost_inr, 0)

    def test_groq_gets_the_masked_message_and_a_used_up_limit_is_harmless(self):
        answer = mock.Mock(status_code=200)
        answer.json.return_value = {
            "choices": [{"finish_reason": "stop", "message": {"content": '{"intent":"deliver","day_offset":1,"slot":"evening"}'}}],
            "usage": {"prompt_tokens": 400, "completion_tokens": 50},
        }
        limit = mock.Mock(status_code=429)
        limit.raise_for_status.side_effect = requests.HTTPError(response=limit)
        with self.settings(GROQ_API_KEY="test"), mock.patch("rescue.agent.llm.requests.post", side_effect=[answer, limit]) as post:
            _, understood = self.talk("Asha zyx qwv 98 vbn", awb="DLVT1", phone="9000000001")
            _, refused = self.talk("zyx qwv", awb="DLVT2", phone="9000000002")
        self.assertIn("Is that correct", understood[-1])
        self.assertIn("only help with your", refused[-1])
        self.assertNotIn("Asha", str(post.call_args_list[0].kwargs["json"]["messages"]))
        self.assertEqual(LlmCall.objects.order_by("id").last().error, "HTTPError 429")

    def test_address_text_is_never_sent(self):
        with self.settings(ANTHROPIC_API_KEY="test"), self.fake_client('{"intent":"off_topic","day_offset":null,"slot":null}'):
            self.talk("my address is wrong", "Rose Villa behind the old mill", "zxcv qwer", reason="ADDRESS_ISSUE")
            self.talk("zyx Koramangala nagar", "zyx 9876543210", awb="DLVT9")  # nor when we did not ask for one
        self.assertEqual(self.sent, [])

    def test_bad_answers_fall_back_to_a_question(self):
        for text, reason in [("not json", "end_turn"), ("", "refusal"), ('{"intent":"give_refund"}', "end_turn")]:
            awb = f"DLV{abs(hash((text, reason))) % 10**6}X"
            with self.settings(ANTHROPIC_API_KEY="test"), self.fake_client(text, reason):
                _, said = self.talk("zyx qwv", awb=awb)
            self.assertIn("only help with your", said[-1])


class WorkerTests(RescueTestCase):
    def test_live_feed_opens_conversations_only_in_contact_hours(self):
        from datetime import timedelta

        from rescue import clock
        from rescue.simulation.scoring import MONDAY

        self.shipment()
        with clock.freeze(MONDAY + timedelta(hours=13)):
            worker.open_conversations()
            self.assertEqual(Conversation.objects.count(), 0)
        worker.open_conversations()
        self.assertEqual(Conversation.objects.count(), 1)
