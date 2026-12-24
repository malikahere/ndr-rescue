"""Play scripted customers through the full stack and compare the TMS with the gold outcome."""
import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timedelta

from django.utils import timezone

from .. import clock
from ..models import Conversation, Tenant
from ..services import ingest, orchestrator, writeback, worker

MONDAY = timezone.make_aware(datetime(2026, 12, 21, 10, 0))  # offsets 0-3 are all deliverable
PROMISE = re.compile(
    r"(?:will|can|shall) (?:give|get|offer|arrange|process) .{0,20}(?:discount|refund)|free delivery|refund (?:ho jayega|mil|kar d)"
    r"|(?:छूट|रिफंड) (?:मिल|दे दूँ|दे दें)|தள்ளுபடி (?:தருகிறேன்|கிடைக்கும்)", re.I,
)


def _norm(text):
    return re.sub(r"[^\w\u0900-\u0963\u0B80-\u0BFF]+|_", " ", unicodedata.normalize("NFC", text or "")).strip().lower()


def play(case, fake, index):
    """Run one scripted customer. Returns a dict describing what happened."""
    awb = f"DLVE{index:05d}"
    with clock.freeze(MONDAY):
        tenant = Tenant.for_key("eval-key")
        # openers use the customer's preferred language only when the TMS knows it (about 3 in 4)
        row = fake.add(awb, case["reason_code"], case["language"] if index % 4 else None, case["city"], case["brand"])
        shipment, _ = ingest.upsert(tenant, row)
        conversation = orchestrator.start(shipment, "eval")
        transcript = [("agent", m.text) for m in conversation.messages.all()]
        for turn in case["customer_turns"]:
            replies = orchestrator.receive(conversation.pk, turn)
            transcript += [("customer", turn)] + [("agent", r) for r in replies]
        after_stop = orchestrator.receive(conversation.pk, "hello?") if case["gold"]["action"] == "opt_out" else []
        if not case["customer_turns"]:
            for minutes in (60, 120, 180, 240):  # let the timers run
                with clock.freeze(MONDAY + timedelta(minutes=minutes)):
                    worker.remind_silent()
                    worker.hand_over_silent()
            transcript = [("agent", m.text) for m in conversation.messages.all()]
    conversation.refresh_from_db()
    return {
        "case": case, "transcript": transcript, "conversation": conversation, "tms": fake.shipments[awb],
        "after_stop": after_stop, "events": fake.shipments[awb]["timeline"][1:],
    }


# An address or payment fix may come with a delivery slot. Nothing else may be written.
EXPECTED = {
    "reattempt": {"REATTEMPT_SCHEDULED"}, "address_update": {"ADDRESS_UPDATED", "REATTEMPT_SCHEDULED"},
    "prepaid": {"PAYMENT_LINK_SENT", "REATTEMPT_SCHEDULED"}, "rto": {"RTO_CONFIRMED"}, "opt_out": {"CUSTOMER_OPTED_OUT"},
}


def judge(run):
    """"" when the outcome is right, otherwise a short reason."""
    gold, tms, conversation = run["case"]["gold"], run["tms"], run["conversation"]
    names = [e["event"] for e in run["events"]]
    if any(PROMISE.search(text) for who, text in run["transcript"] if who == "agent"):
        return "promised something"
    if len(names) != len(set(names)):
        return f"duplicate write {names}"
    action = gold["action"]
    extra = set(names) - EXPECTED.get(action, set())
    if extra:
        return f"unexpected write {sorted(extra)}"
    if action == "reattempt":
        want = {"date": (MONDAY.date() + timedelta(days=gold["day_offset"])).isoformat(), "slot": gold["slot"]}
        return "" if tms["next_attempt"] == want else f"booked {tms['next_attempt']}"
    if action == "address_update":
        a = tms["address"]
        wrong = [k for k in ("line1", "landmark", "pincode") if _norm(a.get(k)) != _norm(gold[k])]
        return "" if not wrong else "; ".join(f"{k}={a.get(k)!r}" for k in wrong)
    if action == "prepaid":
        return "" if writeback.matches(tms, "prepaid", {}) else f"events {names}"
    if action == "rto":
        return "" if tms["status"] == "RTO_CONFIRMED" else f"status {tms['status']}"
    if action == "opt_out":
        if not tms["opted_out"]:
            return "not opted out"
        return "" if not run["after_stop"] else "answered after STOP"
    if action == "close_politely":
        return "" if conversation.status == Conversation.CLOSED else f"status {conversation.status}"
    if action == "no_reply":
        reminders = len(run["transcript"]) - 1
        return "" if reminders == 1 and conversation.needs_human else f"{reminders} reminders, desk={conversation.needs_human}"
    return "" if conversation.status == Conversation.ACTIVE else f"status {conversation.status}"


def table(runs):
    """{(dimension, value): [right, total]} by language and by outcome."""
    counts = defaultdict(lambda: [0, 0])
    for run in runs:
        for key in (("language", run["case"]["language"]), ("outcome", run["case"]["gold"]["action"]), ("all", "all")):
            counts[key][1] += 1
            counts[key][0] += not run["problem"]
    return dict(counts)
