"""HTTP surface: the judges' hooks, the console and its permissions."""
import json
from datetime import timedelta

from django.contrib.auth.models import User
from django.urls import reverse

from rescue import clock
from rescue.agent import replies, speech
from rescue.models import BrandConfig, Conversation, Shipment, Tenant
from rescue.services import metrics, orchestrator, queue, worker
from rescue.simulation.scoring import MONDAY
from rescue.views.api import webhook_token

from .base import RescueTestCase


class EvalHookTests(RescueTestCase):
    def setUp(self):
        super().setUp()
        context = self.settings(EVAL_HOOKS_ENABLED=True)
        context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)

    def post(self, path, body):
        return self.client.post(path, json.dumps(body), content_type="application/json")

    def test_contract(self):
        self.tms.add("DLVE1", language="en")
        started = self.post("/api/eval/conversations", {"awb": "DLVE1", "tms_api_key": "judge"}).json()
        self.assertEqual(set(started), {"conversation_id", "messages"})
        self.assertEqual(set(started["messages"][0]), {"text"})
        path = f"/api/eval/conversations/{started['conversation_id']}/messages"
        self.post(path, {"text": "tomorrow evening"})
        reply = self.post(path, {"text": "yes"}).json()
        self.assertIn("Done", reply["messages"][0]["text"])
        self.assertEqual(self.booked("DLVE1"), 1)  # already in the TMS when the reply returns

    def test_start_twice_returns_the_same_conversation(self):
        self.tms.add("DLVE1")
        body = {"awb": "DLVE1", "tms_api_key": "judge"}
        self.assertEqual(self.post("/api/eval/conversations", body).json(), self.post("/api/eval/conversations", body).json())

    def test_stop_by_one_test_customer_does_not_silence_the_next(self):
        """The sandbox gives every hand-made NDR the same phone number."""
        for awb in ("DLVE1", "DLVE2"):
            self.tms.add(awb, phone="9167021521")
        first = self.post("/api/eval/conversations", {"awb": "DLVE1", "tms_api_key": "judge"}).json()
        path = f"/api/eval/conversations/{first['conversation_id']}/messages"
        self.assertEqual(len(self.post(path, {"text": "STOP"}).json()["messages"]), 1)
        self.assertEqual(self.post(path, {"text": "hello"}).json(), {"messages": []})
        second = self.post("/api/eval/conversations", {"awb": "DLVE2", "tms_api_key": "judge"}).json()
        self.assertEqual(len(second["messages"]), 1)

    def test_errors(self):
        self.assertEqual(self.post("/api/eval/conversations", {"awb": "X"}).status_code, 400)
        self.assertEqual(self.post("/api/eval/conversations", {"awb": "NOPE", "tms_api_key": "judge"}).status_code, 404)
        self.assertEqual(self.post("/api/eval/conversations/not-a-uuid/messages", {"text": "hi"}).status_code, 404)
        self.assertEqual(self.client.post("/api/eval/conversations", "[]", content_type="application/json").status_code, 400)

    def test_hidden_when_disabled(self):
        with self.settings(EVAL_HOOKS_ENABLED=False):
            self.assertEqual(self.post("/api/eval/conversations", {}).status_code, 404)

    def test_the_key_is_not_stored_in_clear(self):
        self.tms.add("DLVE1")
        self.post("/api/eval/conversations", {"awb": "DLVE1", "tms_api_key": "judge-secret"})
        tenant = Tenant.objects.get(kind="eval")
        self.assertNotIn("judge-secret", tenant.key_encrypted + tenant.key_hash)
        self.assertEqual(tenant.api_key, "judge-secret")


class EvalIsolationTests(RescueTestCase):
    def test_brand_settings_do_not_reach_the_eval_hooks(self):
        BrandConfig.for_brand("boAt")
        BrandConfig.objects.update(allowed_actions=["reattempt"], languages=["en"])
        shipment = self.shipment()
        self.assertEqual(BrandConfig.for_shipment(shipment).allowed_actions, ["reattempt"])
        shipment.tenant.kind = "eval"
        self.assertIn("prepaid", BrandConfig.for_shipment(shipment).allowed_actions)


class ConsoleTests(RescueTestCase):
    def setUp(self):
        super().setUp()
        self.ops = User.objects.create_user("ops")
        self.other = User.objects.create_user("other")
        self.lead = User.objects.create_user("lead", is_staff=True)
        self.client.force_login(self.ops)

    def act(self, conversation, **data):
        return self.client.post(reverse("conversation-action", args=[conversation.pk]), data, follow=True)

    def test_login_is_required(self):
        self.client.logout()
        for name in ("console", "metrics", "brands", "llm-audit"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 302, name)

    def test_pages_render_and_filter(self):
        conversation, _ = self.talk("tomorrow evening", "yes")
        for url in (reverse("console"), reverse("console") + "?partial=1", reverse("metrics"), reverse("brands"),
                    reverse("conversation", args=[conversation.pk]), reverse("chat", args=[conversation.pk]), reverse("call", args=[conversation.pk]), "/", "/healthz"):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertContains(self.client.get(reverse("console") + "?outcome=reattempt"), "DLVT1")
        self.assertNotContains(self.client.get(reverse("console") + "?outcome=rto"), "DLVT1</a>")

    def test_phone_is_masked_on_screen(self):
        conversation, _ = self.talk()
        page = self.client.get(reverse("conversation", args=[conversation.pk]))
        self.assertNotContains(page, "9812345678")
        self.assertContains(page, "******5678")

    def test_rejected_form_keeps_what_was_typed(self):
        conversation, _ = self.talk()
        self.act(conversation, action="take")
        page = self.act(conversation, action="address", line1="Flat 9, Rose Villa", landmark="", pincode="999999")
        self.assertContains(page, "Not saved")
        self.assertContains(page, "Flat 9, Rose Villa")
        self.assertNotContains(self.client.get(reverse("conversation", args=[conversation.pk])), "Flat 9, Rose Villa")

    def test_only_a_lead_opens_the_llm_audit(self):
        self.assertContains(self.client.get(reverse("llm-audit"), follow=True), "Only a lead")
        self.client.force_login(self.lead)
        self.assertEqual(self.client.get(reverse("llm-audit")).status_code, 200)

    def test_customer_text_is_escaped(self):
        conversation, _ = self.talk("<script>alert(1)</script>")
        self.assertNotContains(self.client.get(reverse("conversation", args=[conversation.pk])), "<script>alert")

    def test_takeover_silences_the_agent_until_release(self):
        conversation, _ = self.talk()
        self.act(conversation, action="take")
        self.assertEqual(orchestrator.receive(conversation.pk, "tomorrow evening"), [])
        self.act(conversation, action="say", text="Hello, this is Fatima")
        self.assertEqual(conversation.messages.last().author, "desk")
        self.act(conversation, action="release")
        self.assertTrue(orchestrator.receive(conversation.pk, "tomorrow evening"))

    def test_desk_booking_goes_through_the_same_outbox(self):
        conversation, _ = self.talk()
        self.act(conversation, action="take")
        self.tms.script = ["lose"]
        for _ in range(2):  # a double click
            self.act(conversation, action="reattempt", date="2026-12-22", slot="morning")
        self.assertEqual(self.booked(), 1)
        self.act(conversation, action="reattempt", date="2026-12-27", slot="morning")  # a Sunday
        self.assertEqual(self.booked(), 1)

    def test_only_the_person_who_took_over_can_act(self):
        conversation, _ = self.talk()
        self.act(conversation, action="take")
        self.client.force_login(self.other)
        self.act(conversation, action="say", text="hi")
        self.act(conversation, action="rto")
        self.assertEqual(self.state()["status"], "NDR")
        self.assertFalse(conversation.messages.filter(author="desk").exists())

    def test_only_leads_change_brands_and_see_the_audit(self):
        self.talk()
        brand = BrandConfig.objects.get(name="boAt")
        body = {"id": brand.pk, "tone": "formal", "actions": ["reattempt"], "languages": ["en"]}
        self.client.post(reverse("brands"), body)
        brand.refresh_from_db()
        self.assertEqual(brand.tone, "friendly")
        self.assertEqual(self.client.get(reverse("llm-audit")).status_code, 302)
        self.client.force_login(self.lead)
        self.client.post(reverse("brands"), body)
        brand.refresh_from_db()
        self.assertEqual((brand.tone, brand.allowed_actions), ("formal", ["reattempt"]))
        self.assertEqual(self.client.get(reverse("llm-audit")).status_code, 200)

    def test_metrics_add_up(self):
        from rescue.services import metrics

        self.talk("tomorrow evening", "yes", awb="DLVM1", phone="9000000001")
        self.talk("I never ordered this", "yes", awb="DLVM2", phone="9000000002")
        self.talk(awb="DLVM3", phone="9000000003")
        m = metrics.summary(Conversation.objects.all())
        self.assertEqual((m["contacted"], m["replied"], m["resolved"], m["rescued"], m["returned"]), (3, 2, 2, 1, 1))
        self.assertAlmostEqual(m["cost_per_rescue"], round(7 * 0.145, 2), places=1)


class WebhookTests(RescueTestCase):
    def test_it_only_makes_us_poll_sooner(self):
        """Nothing in the body is trusted: the shipment comes from the TMS itself."""
        self.tms.add("DLVW1")
        url = reverse("tms-webhook", args=[webhook_token()])
        self.client.post(url, json.dumps({"event": "ndr.created", "data": {"awb": "DLVW1"}}), content_type="application/json")
        self.client.post(url, json.dumps({"data": {"awb": "FORGED"}}), content_type="application/json")
        self.assertEqual(Shipment.objects.count(), 0)
        worker.poll_feed()
        self.assertEqual(list(Shipment.objects.values_list("awb", flat=True)), ["DLVW1"])

    def test_wrong_token(self):
        self.assertEqual(self.client.post("/api/tms/webhook/guess/", "{}", content_type="application/json").status_code, 404)


class MetricsTests(RescueTestCase):
    def numbers(self):
        return metrics.summary(Conversation.objects.all())

    def test_rescued_needs_a_booked_delivery_that_has_not_failed(self):
        self.talk("tomorrow evening", "yes")
        self.talk("Send me the UPI link", "yes", awb="DLVT2", reason="COD_NOT_READY")
        self.talk("STOP", awb="DLVT3", phone="9812345670")
        self.talk("I don't want it, cancel", "yes", awb="DLVT4", reason="CUSTOMER_REFUSED")
        m = self.numbers()
        self.assertEqual((m["contacted"], m["opted_out"], m["returned"]), (4, 1, 1))
        self.assertEqual((m["rescued"], m["half_way"]), (1, 1))  # a payment link alone is not a rescue
        Conversation.objects.filter(shipment__awb="DLVT1").update(failed_again=True)
        self.assertEqual(self.numbers()["rescued"], m["rescued"] - 1)

    def test_a_shipment_counts_once(self):
        first, _ = self.talk("tomorrow evening", "yes")
        second = Conversation.objects.create(shipment=first.shipment, language="en")
        Conversation.objects.filter(pk=second.pk).update(started_at=first.started_at + timedelta(days=1))
        second.messages.create(author="agent", text="Hello again")
        self.assertEqual((self.numbers()["contacted"], self.numbers()["rescued"]), (1, 0))

    def test_median_time_is_hidden_below_five_resolved_chats(self):
        for i in range(5):
            self.assertIsNone(self.numbers()["median_minutes"])
            self.talk("tomorrow evening", "yes", awb=f"DLVMED{i}", phone=f"900000001{i}")
        m = self.numbers()
        self.assertEqual(m["resolved"], 5)
        self.assertIsNotNone(m["median_minutes"])

    def test_the_30_minutes_run_in_contact_hours(self):
        Tenant.objects.update(created_at=MONDAY - timedelta(days=2))
        night, morning = MONDAY - timedelta(hours=11), MONDAY - timedelta(hours=1)  # 11 pm and 9 am; now it is 10
        for awb, failed, contacted in (("N1", night, timedelta(hours=9, minutes=20)), ("N2", night, timedelta(hours=10)), ("N3", morning, None),
                                       ("N4", MONDAY - timedelta(minutes=5), None)):
            shipment = self.shipment(awb, attempted_at=failed)
            if contacted:
                Conversation.objects.create(shipment=shipment, started_at=failed + contacted)
        # N1 in time at 8:20, N2 late at 9:00, N3 never contacted, N4 not due yet
        self.assertEqual(metrics.reached_on_time(Shipment.objects.all()), {"count": 3, "pct": 33.3})


class VoiceCallTests(RescueTestCase):
    def call(self, conversation, text=None):
        url = reverse("chat-messages", args=[conversation.pk])
        response = self.client.post(url, {"text": text, "by_voice": "1"}) if text else self.client.get(url)
        return response.json()

    def test_hinglish_is_shown_in_latin_letters_and_spoken_in_hindi(self):
        conversation, _ = self.talk(language="hinglish")
        data = self.call(conversation, "कल शाम को भेज दो")  # speech recognition writes Devanagari
        reply = data["messages"][-1]
        self.assertIn("deliver karenge", reply["text"])
        self.assertIn("डिलीवर करेंगे", reply["speech"])
        self.assertIn("4 से 8 बजे", reply["speech"])
        self.assertIn("हाँ बोलिए", reply["speech"])
        self.assertEqual(reply["voice"], "hi-IN")
        conversation.refresh_from_db()
        self.assertEqual(conversation.language, "hinglish")

    def test_typing_devanagari_still_switches_to_hindi(self):
        conversation, _ = self.talk("कल शाम को भेज दो", language="hinglish")
        self.assertEqual(conversation.language, "hi")

    def test_tamil_is_spoken_by_a_tamil_voice(self):
        conversation, _ = self.talk(language="ta")
        opener = self.call(conversation)["messages"][0]
        self.assertEqual(opener["voice"], "ta-IN")
        self.assertNotIn("STOP", opener["speech"])
        reply = self.call(conversation, "நாளை மாலை")["messages"][-1]
        self.assertIn("4 முதல் 8 மணி வரை", reply["speech"])

    def test_a_person_typing_in_the_desk_is_read_by_the_matching_voice(self):
        conversation, _ = self.talk(language="hinglish")
        orchestrator.send(conversation, "Hello, this is Fatima", "desk")
        self.assertEqual(self.call(conversation)["messages"][-1]["voice"], "en-IN")

    def test_every_template_can_be_spoken(self):
        facts = dict(name="Malika", brand="boAt", item="Buds", amount=399, payment="COD", support="our team", link="https://pay.example/1",
                     url="https://x.example", day="2026-01-07", slot="evening", pincode="560038", line1="12/4 MG Road", landmark="SBI")
        for key in replies.T:
            for language in ("en", "hinglish", "hi", "ta"):
                spoken = speech.render(key, language, **facts)
                self.assertEqual(bool(spoken), key not in speech.SILENT, key)
                self.assertNotRegex(spoken, r"https?:|₹|\d-\d|लिखें", f"{key} {language}")
        self.assertIn("12/4", speech.render("confirm_address", "hinglish", **facts))

    def test_asking_for_a_human_out_loud(self):
        conversation, _ = self.talk("ह्यूमन", language="hi")
        self.assertTrue(conversation.needs_human)


class DeskQueueTests(RescueTestCase):
    def setUp(self):
        super().setUp()
        self.ops = User.objects.create_user("ops")
        self.client.force_login(self.ops)

    def order(self):
        return [c.shipment.awb for c in self.client.get(reverse("console")).context["page"]]

    def test_longest_waiting_customer_first_and_silent_ones_after(self):
        silent, _ = self.talk(awb="SILENT", phone="9000000001")
        for minutes, awb in ((0, "FIRST"), (20, "SECOND")):
            with clock.freeze(MONDAY + timedelta(minutes=minutes)):
                self.talk("I want to talk to a human", awb=awb, phone=f"90000001{minutes:02}")
        with clock.freeze(MONDAY + timedelta(minutes=30)):
            orchestrator.hand_to_desk(silent, queue.SILENT)
            self.talk(awb="NEW", phone="9000000004")
        self.assertEqual(self.order(), ["FIRST", "SECOND", "SILENT", "NEW"])
        page = self.client.get(reverse("console"))
        self.assertEqual(page.context["queue"], {"total": 3, "waiting": 2})
        self.assertContains(page, "Waiting ", count=2)

    def test_asking_twice_does_not_lose_your_place(self):
        first, _ = self.talk("I want to talk to a human", awb="FIRST", phone="9000000001")
        with clock.freeze(MONDAY + timedelta(minutes=5)):
            self.talk("I want to talk to a human", awb="SECOND", phone="9000000002")
        with clock.freeze(MONDAY + timedelta(minutes=9)):
            orchestrator.receive(first.pk, "let me talk to a manager")
        self.assertEqual(self.order(), ["FIRST", "SECOND"])

    def test_after_a_take_over_the_wait_starts_at_the_unanswered_message(self):
        chat, _ = self.talk("I want to talk to a human")
        orchestrator.take_over(chat.pk, self.ops)
        with clock.freeze(MONDAY + timedelta(minutes=10)):
            orchestrator.desk_message(chat.pk, self.ops, "Hello, how can I help?")
        for minutes in (12, 15):
            with clock.freeze(MONDAY + timedelta(minutes=minutes)):
                orchestrator.receive(chat.pk, "where is it")
        row = self.client.get(reverse("console")).context["page"][0]
        self.assertEqual(row.waiting_since, MONDAY + timedelta(minutes=12))

    def test_says_nobody_came_can_be_filtered(self):
        self.talk("nobody came", awb="NOBODY", phone="9000000001")
        self.talk(awb="OTHER", phone="9000000002")
        self.assertEqual([c.shipment.awb for c in self.client.get(reverse("console") + "?nobody_came=1").context["page"]], ["NOBODY"])


class HonestHeadlineTests(RescueTestCase):
    def test_only_the_live_feed_counts_unless_a_source_is_picked(self):
        self.client.force_login(User.objects.create_user("ops"))
        self.talk(awb="LIVE", phone="9000000001")
        for number, source in enumerate(("demo", "simulated", "eval")):
            self.source = source
            self.talk("tomorrow evening", "yes", awb=source, phone=f"900000001{number}")
        for name in ("metrics", "console"):
            page = self.client.get(reverse(name))
            self.assertEqual((page.context["m"]["contacted"], page.context["m"]["rescued"]), (1, 0), name)
            self.assertContains(page, "made up and almost never answer")
            self.assertEqual(self.client.get(reverse(name) + "?source=demo").context["m"]["rescued"], 1, name)
        page = self.client.get(reverse("metrics"))
        self.assertEqual({row["value"] for row in page.context["by_source"]}, {"live", "demo", "simulated", "eval"})
        self.assertEqual(sum(row["contacted"] for row in page.context["by_reason"]), 1)
