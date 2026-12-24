"""No double bookings, whatever the TMS does. This is the constraint couriers pay for."""
import threading
import time
from datetime import timedelta
from unittest import mock

from django.db import connection
from django.test import TransactionTestCase

from rescue import clock
from rescue.models import Conversation, Tenant, WriteBack
from rescue.services import ingest, orchestrator, worker, writeback
from rescue.simulation.fake_tms import FakeTms
from rescue.simulation.scoring import MONDAY

from .base import RescueTestCase

PLAN = {"date": "2026-12-22", "slot": "evening"}


class ExactlyOnceTests(RescueTestCase):
    def write(self, script, payload=PLAN, action="reattempt"):
        shipment = getattr(self, "_shipment", None) or self.shipment()
        self._shipment = shipment
        self.tms.script = list(script)
        return writeback.execute(writeback.request(shipment, action, payload))

    def posts(self):
        return [r for r in self.tms.requests if r[0] == "POST"]

    def test_lost_response_is_confirmed_by_reading_back(self):
        row = self.write(["lose"])
        self.assertEqual((row.status, row.confirmed_by), ("done", "readback"))
        self.assertEqual(self.booked(), 1)
        self.assertEqual(len(self.posts()), 1)  # the write was never sent twice

    def test_failure_before_the_write_is_retried(self):
        row = self.write(["fail", "fail", "ok"])
        self.assertEqual((row.status, row.confirmed_by), ("done", "response"))
        self.assertEqual(self.booked(), 1)

    def test_lost_response_and_blind_readback_still_books_once(self):
        """Even if the read-back fails too, the idempotency key makes the retry harmless."""
        with mock.patch("rescue.services.writeback._read_back", return_value=None):
            row = self.write(["lose", "lose", "ok"])
        self.assertEqual((row.status, row.confirmed_by), ("done", "replay"))
        self.assertEqual(self.booked(), 1)

    def test_rate_limit_is_waited_out(self):
        self.assertEqual(self.write(["429", "ok"]).status, "done")
        self.assertEqual(self.booked(), 1)

    def test_same_request_twice_is_one_write(self):
        first, second = self.write(["ok"]), self.write(["ok"])
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(self.booked(), 1)

    def test_changing_back_to_an_earlier_slot_is_a_new_write(self):
        self.write(["ok"])
        self.write(["ok"], {**PLAN, "slot": "morning"})
        self.write(["ok"])
        self.assertEqual(self.state()["next_attempt"]["slot"], "evening")

    def test_keys_never_collide_between_shipments(self):
        a = writeback.request(self.shipment("DLVA"), "reattempt", PLAN)
        b = writeback.request(self.shipment("DLVB"), "reattempt", PLAN)
        self.assertNotEqual(a.idempotency_key, b.idempotency_key)

    def test_reply_about_another_shipment_is_not_success(self):
        """The TMS keeps keys per tenant. If one ever replayed another AWB, we must notice."""
        row = writeback.request(self.shipment("DLVA"), "reattempt", PLAN)
        self.tms.keys[row.idempotency_key] = {"awb": "DLVB", "status": "REATTEMPT_SCHEDULED"}
        self.assertEqual(writeback.execute(row).error_code, "WRONG_SHIPMENT_REPLAYED")

    def test_outage_parks_the_write_and_the_worker_finishes_it(self):
        with mock.patch("rescue.tms.TmsClient.pause", return_value=False):
            self.tms.fail_before = 1
            conversation, replies = self.talk("tomorrow evening", "yes")
        self.assertIn("slow", replies[-1])
        self.assertEqual(self.booked(), 0)
        self.tms.fail_before = 0
        with clock.freeze(MONDAY + timedelta(hours=1)):
            worker.finish_parked_writes()
        conversation.refresh_from_db()
        self.assertEqual((conversation.outcome, self.booked()), ("reattempt", 1))
        self.assertIn("Done", conversation.messages.last().text)

    def test_crash_after_the_tms_accepted(self):
        """The process died between the TMS saying yes and us saving it. The retry must not re-book."""
        row = writeback.request(self.shipment(), "reattempt", PLAN)
        with mock.patch("rescue.services.writeback._finish", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            writeback.execute(row)
        row = WriteBack.objects.get(pk=row.pk)
        self.assertEqual(row.status, "pending")
        self.assertEqual(writeback.execute(row).confirmed_by, "readback")
        self.assertEqual(self.booked(), 1)

    def test_every_action_survives_lost_responses(self):
        self.tms.lose_after = 1.0
        address = {"line1": "B-17", "landmark": "ATM", "city": "Pune", "pincode": "411021"}
        for i, (action, payload) in enumerate([("address", address), ("prepaid", {"mode": "prepaid"}), ("rto", {"reason": "x"}), ("opt_out", {})]):
            awb = f"DLVX{i}"
            row = writeback.execute(writeback.request(self.shipment(awb), action, payload))
            self.assertEqual(row.status, "done", action)
            self.assertEqual(len(self.state(awb)["timeline"]), 2, action)


class DoubleTapTests(TransactionTestCase):
    """Two "yes" messages at the same moment, on real threads."""

    def test_two_simultaneous_yes_book_once(self):
        fake = FakeTms()
        with fake.installed(), self.settings(ANTHROPIC_API_KEY=""):
            tenant = Tenant.for_key("k")
            shipment, _ = ingest.upsert(tenant, fake.add("DLVD", language="en"))
            conversation = orchestrator.start(shipment)
            day = "tomorrow" if (clock.ist_today() + timedelta(1)).weekday() != 6 else "day after tomorrow"
            orchestrator.receive(conversation.pk, f"{day} evening")

            errors = []

            def yes():
                try:
                    orchestrator.receive(conversation.pk, "yes")
                except Exception as exc:  # a crashed thread must fail the test, not hide
                    errors.append(exc)
                finally:
                    connection.close()

            threads = [threading.Thread(target=yes) for _ in range(3)]
            [t.start() for t in threads]
            [t.join() for t in threads]
        self.assertEqual(errors, [])
        self.assertEqual(conversation.messages.filter(author="customer").count(), 4)
        self.assertEqual(len(fake.events("DLVD", "REATTEMPT_SCHEDULED")), 1)
        self.assertEqual(Conversation.objects.get().outcome, "reattempt")


class RateLimitTests(RescueTestCase):
    def test_window_blocks_the_31st_call_and_background_stops_earlier(self):
        from rescue.tms import RateLimiter, TmsUnavailable

        with self.settings(TMS_RATE_PER_MINUTE=30, TMS_BACKGROUND_RATE=18):
            background, live = RateLimiter(self.tenant, background=True), RateLimiter(self.tenant)
            for _ in range(18):
                background.acquire("GET", "/x", time.monotonic())
            with self.assertRaises(TmsUnavailable):
                background.acquire("GET", "/x", time.monotonic())
            for _ in range(12):  # what is left is reserved for customers who are waiting
                live.acquire("GET", "/x", time.monotonic())
            with self.assertRaises(TmsUnavailable):
                live.acquire("GET", "/x", time.monotonic())


class IngestTests(RescueTestCase):
    def test_pagination_and_repeat_polls(self):
        from rescue.tms import TmsClient

        for i in range(120):
            self.tms.add(f"DLVP{i}")
        client = TmsClient(self.tenant)
        self.assertEqual(len(ingest.poll(client, full=True)), 120)
        self.assertEqual(ingest.poll(client, full=True), [])
        self.tms.add("DLVNEW")
        self.assertEqual([s.awb for s in ingest.poll(client, full=False)], ["DLVNEW"])
