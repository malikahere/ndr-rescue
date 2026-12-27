"""The headline figures, the risk score, verified TMS updates and the health check."""
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.db import DatabaseError
from django.urls import reverse

from rescue import clock
from rescue.models import Lease, Shipment, WriteBack
from rescue.services import orchestrator, risk
from rescue.simulation import fake_tms
from rescue.simulation.scoring import MONDAY

from .base import RescueTestCase


class KpiTests(RescueTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(User.objects.create_user("ops", password="x"))

    def kpi(self, query=""):
        response = self.client.get(reverse("metrics") + query)
        self.assertEqual(response.status_code, 200)
        return response.context["kpi"]

    def test_the_figures_come_from_the_shipments(self):
        self.talk("tomorrow evening", "yes", awb="DLVA")  # recovered
        self.talk("I don't want it", "yes", awb="DLVB")  # returned
        self.talk(awb="DLVC")  # no answer
        self.shipment("DLVD")  # nobody contacted yet
        k = self.kpi()
        self.assertEqual((k["shipments"], k["recovered"], k["successful"], k["returned"], k["rto_pct"]), (4, 1, 0, 1, 25.0))
        self.assertEqual(k["failures"], sum(Shipment.objects.values_list("attempt_no", flat=True)))
        self.assertEqual((k["saved_low"], k["saved_high"]), (150, 200))
        with clock.freeze(MONDAY + timedelta(days=2)):  # Tuesday has passed and no new failure came in
            self.assertEqual(self.kpi()["successful"], 1)

    def test_a_second_failure_takes_the_saving_back(self):
        conversation, _ = self.talk("tomorrow evening", "yes")
        conversation.failed_again = True
        conversation.save()
        k = self.kpi()
        self.assertEqual((k["recovered"], k["saved_low"]), (0, 0))

    def test_filters_and_sources_are_kept_apart(self):
        self.talk("tomorrow evening", "yes", awb="DLVA")
        self.source = "demo"
        self.talk("tomorrow evening", "yes", awb="DLVB")
        self.assertEqual(self.kpi()["shipments"], 1)
        self.assertEqual(self.kpi("?source=demo")["shipments"], 1)
        self.assertEqual(self.kpi("?brand=nobody")["shipments"], 0)
        self.assertEqual(self.kpi("?outcome=rto")["shipments"], 0)


class RiskTests(RescueTestCase):
    def score(self, awb="DLVT1"):
        return risk.explain(Shipment.objects.get(awb=awb).pk)

    def test_the_score_is_the_sum_of_its_reasons(self):
        for i, reason in enumerate(("CUSTOMER_REFUSED", "ADDRESS_ISSUE", "CUSTOMER_NOT_REACHABLE", "COD_NOT_READY", "FUTURE_DELIVERY_REQUESTED")):
            self.shipment(f"DLV{i}", reason=reason)
            s = self.score(f"DLV{i}")
            self.assertTrue(s.risk_reasons)
            self.assertEqual(s.risk, max(0, min(100, sum(points for _, points in s.risk_reasons))))
        self.assertGreater(self.score("DLV0").risk, self.score("DLV4").risk)

    def test_a_booking_lowers_it_and_a_return_ends_it(self):
        conversation, _ = self.talk()
        before = self.score().risk
        orchestrator.receive(conversation.pk, "tomorrow evening")
        orchestrator.receive(conversation.pk, "yes")
        self.assertLess(self.score().risk, before)
        Shipment.objects.update(tms_status="RTO_CONFIRMED")
        s = self.score()
        self.assertEqual((s.risk, s.risk_level), (None, ""))
        self.assertEqual(risk.most_at_risk(Shipment.objects.all()), [])

    def test_silence_and_repeated_failure_raise_it(self):
        conversation, _ = self.talk()
        before = self.score().risk
        conversation.reminder_sent_at = clock.now()
        conversation.save()
        self.assertEqual(self.score().risk, before + 15)
        Shipment.objects.update(attempt_no=3)
        self.assertIn("Failed three times or more", dict(self.score().risk_reasons))

    def test_the_console_shows_filters_and_orders_by_it(self):
        self.client.force_login(User.objects.create_user("ops", password="x"))
        chats = {}
        for awb, reason in (("DLVLOW", "FUTURE_DELIVERY_REQUESTED"), ("DLVHIGH", "CUSTOMER_REFUSED")):
            chats[awb], _ = self.talk(awb=awb, reason=reason)
        Shipment.objects.filter(awb="DLVHIGH").update(attempt_no=2, courier_remark="Customer says not ordered")
        Shipment.objects.filter(awb="DLVLOW").update(attempt_no=1)
        for chat in chats.values():
            orchestrator.hand_to_desk(chat, "no reply after one reminder")
        page = self.client.get(reverse("console")).context["page"]
        self.assertEqual([c.shipment.awb for c in page], ["DLVHIGH", "DLVLOW"])
        page = self.client.get(reverse("console") + "?risk=1").context["page"]
        self.assertEqual([c.shipment.awb for c in page], ["DLVHIGH"])
        self.assertContains(self.client.get(reverse("metrics")), "Says it was not ordered")
        self.assertContains(self.client.get(reverse("conversation", args=[chats["DLVHIGH"].pk])), "Risk of failing again")


class VerifiedWriteTests(RescueTestCase):
    """The TMS answers 200 but the change is not there."""

    def test_an_ok_without_the_change_is_not_reported_as_booked(self):
        with mock.patch.object(fake_tms.FakeTms, "_apply", return_value=None):
            conversation, replies = self.talk("tomorrow evening", "yes")
        row = WriteBack.objects.get()
        self.assertEqual((row.status, row.error_code), (WriteBack.FAILED, "NOT_SAVED"))
        self.assertNotIn("Done", replies[-1])
        self.assertTrue(conversation.needs_human)

    def test_a_true_ok_is_still_one_call(self):
        self.talk("tomorrow evening", "yes")
        row = WriteBack.objects.get()
        self.assertEqual((row.status, row.confirmed_by, row.attempts), (WriteBack.DONE, "response", 1))


class HealthTests(RescueTestCase):
    def test_a_dead_worker_is_reported(self):
        self.assertIn("the background worker is not running", self.client.get("/healthz").json()["problems"])
        Lease.take("worker", "w", seconds=60)
        self.assertEqual(self.client.get("/healthz").json()["problems"], [])

    def test_no_database_is_a_503_and_ping_still_answers(self):
        with mock.patch("rescue.views.api.Lease.objects.filter", side_effect=DatabaseError):
            response = self.client.get("/healthz")
        self.assertEqual((response.status_code, response.json()["ok"]), (503, False))
        self.assertEqual(self.client.get("/ping").status_code, 200)
