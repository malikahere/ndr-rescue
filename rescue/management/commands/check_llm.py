"""Does the optional LLM fallback work with the key in .env?

    python manage.py check_llm

Sends a few messages the rules cannot read to the real model, then plays one short chat.
Uses a throwaway in-memory database and the fake TMS: no customer or parcel is touched.
Makes 7 real API calls.
"""
import logging

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from rescue import clock
from rescue.agent import llm
from rescue.agent.signals import Signals
from rescue.models import LlmCall, Tenant
from rescue.services import ingest, orchestrator
from rescue.simulation.fake_tms import FakeTms

PHONE = "9876543210"
CASES = [  # message, labels a person would accept
    ("I will be around once the kids are back from school", {"deliver"}),
    ("ghar pe rahungi jab bachche school se aa jayein", {"deliver"}),
    ("I'd rather settle it on my phone", {"pay_online"}),
    ("எனக்கு இது இப்போது பயன்படாது", {"refuse"}),
    ("who won the cricket match", {"off_topic"}),
    (f"I will be around once the kids are back, {PHONE}", {"deliver"}),  # the agent would not send this; masking is the second net
]
PRIVATE = "the house you went to is my old one"  # may hold part of an address, so it must stay with us
UNCLEAR = "I'd rather settle it on my phone"


class Command(BaseCommand):
    help = __doc__

    def handle(self, *args, **options):
        if not llm.available():
            raise CommandError("No key. Add GROQ_API_KEY (free) or ANTHROPIC_API_KEY to .env, save, and run this again.")
        logging.disable(logging.WARNING)
        connection.settings_dict["TEST"]["NAME"] = None  # in memory
        connection.creation.create_test_db(verbosity=0, autoclobber=True)
        self.stdout.write(f"model: {llm.model()}\n")
        problems = [p for p in (self.label(*case) for case in CASES) if p]
        problems += self.chat()
        calls = LlmCall.objects.all()
        if any(PHONE in call.prompt for call in calls):
            problems.append("a phone number was sent to the model")
        self.stdout.write(f"\n{len(calls)} calls, Rs {sum(float(c.cost_inr or 0) for c in calls):.2f} in total")
        if problems:
            raise CommandError("; ".join(problems))
        self.stdout.write(self.style.SUCCESS("The LLM fallback works."))

    def label(self, text, accepted):
        by_rules = not Signals(text, "").is_empty
        answer = llm.classify(text, [], "", clock.ist_today())
        error = LlmCall.objects.latest("pk").error
        got = answer["intent"] if answer else error or "no usable answer"
        ok = got in accepted
        self.stdout.write(f"{'ok   ' if ok else 'WRONG'} {got:14} {text}{'  (the rules read this one now)' if by_rules else ''}")
        if error.endswith(" 401"):
            raise CommandError("The key was not accepted. Check it was copied whole.")
        return "" if ok else f"{text!r} gave {got}"

    def chat(self):
        """One chat through the whole agent. A label may steer it, but must not book anything."""
        fake = FakeTms()
        with fake.installed():
            tenant = Tenant.for_key("check-llm", kind="pilot", name="Check")
            shipment, _ = ingest.upsert(tenant, fake.add("DLVLLM1", language="en"))
            conversation = orchestrator.start(shipment, "eval")
            problems = []
            for text, asks_llm in ((PRIVATE, False), (UNCLEAR, True)):
                before = LlmCall.objects.count()
                replies = orchestrator.receive(conversation.pk, text)
                asked = LlmCall.objects.count() > before
                self.stdout.write(f"\ncustomer: {text}   [{'asked the LLM' if asked else 'kept away from the LLM'}]")
                for reply in replies:
                    self.stdout.write(f"agent:    {getattr(reply, 'text', reply)}")
                if asked != asks_llm:
                    problems.append(f"{text!r} {'was sent to' if asked else 'never reached'} the LLM")
            if fake.events("DLVLLM1", "REATTEMPT_SCHEDULED") or fake.events("DLVLLM1", "PAYMENT_LINK_SENT"):
                problems.append("something was booked without a yes")
            return problems
