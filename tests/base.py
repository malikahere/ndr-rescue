"""Shared helpers: a fake TMS and a frozen Monday morning."""
import logging

from django.test import TestCase

from rescue import clock
from rescue.models import Tenant
from rescue.services import ingest, orchestrator
from rescue.simulation.fake_tms import FakeTms
from rescue.simulation.scoring import MONDAY


class RescueTestCase(TestCase):
    source = "live"

    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.tms = FakeTms()
        for context in (self.tms.installed(), clock.freeze(MONDAY), self.settings(GROQ_API_KEY="", ANTHROPIC_API_KEY="", TMS_API_KEY="pilot-key")):
            context.__enter__()
            self.addCleanup(context.__exit__, None, None, None)
        self.tenant = Tenant.for_key("pilot-key", kind="pilot", name="Pilot")

    def shipment(self, awb="DLVT1", **fields):
        shipment, _ = ingest.upsert(self.tenant, self.tms.add(awb, **{"language": "en", **fields}))
        return shipment

    def talk(self, *turns, awb="DLVT1", **fields):
        """Start a conversation, say each turn, return (conversation, all replies)."""
        conversation = orchestrator.start(self.shipment(awb, **fields), self.source)
        replies = []
        for turn in turns:
            replies += orchestrator.receive(conversation.pk, turn)
        conversation.refresh_from_db()
        return conversation, replies

    def state(self, awb="DLVT1"):
        return self.tms.shipments[awb]

    def booked(self, awb="DLVT1"):
        return len(self.tms.events(awb, "REATTEMPT_SCHEDULED"))
