"""Runs conversations: stores messages, asks the brain, performs TMS writes, answers the customer."""
import logging
import time
from contextlib import contextmanager
from datetime import timedelta

from django.db.models import Q

from .. import clock
from ..agent import brain, language, llm, replies, schedule
from ..models import BrandConfig, Conversation, Message, Pincode, WriteBack
from ..tms import TmsClient, TmsError, TmsUnavailable
from . import nudge, optout, timeline, writeback

log = logging.getLogger(__name__)

# --- sending ---


def send(conversation, text, author="agent"):
    """The only way a message leaves the system. Refuses to write to an opted-out customer."""
    if optout.is_opted_out(conversation.shipment, conversation.source):
        log.warning("blocked a message to an opted-out customer, conversation %s", conversation.pk)
        return None
    return _store(conversation, text, author)


def _store(conversation, text, author):
    message = Message.objects.create(conversation=conversation, author=author, text=text)
    nudge.wake_worker()
    stamp = "last_inbound_at" if author == "customer" else "last_outbound_at"
    setattr(conversation, stamp, message.created_at)
    conversation.save(update_fields=[stamp])
    return message


def _render(conversation, key, values):
    shipment = conversation.shipment
    config = BrandConfig.for_brand(shipment.brand)
    facts = {
        "name": shipment.first_name, "brand": shipment.brand, "item": shipment.item, "amount": shipment.cod_amount,
        "payment": "COD" if shipment.payment_mode == "COD" else "online",
        "support": config.support_contact or "support@dellivery.example",
        "link": shipment.payment_link,
    }
    return replies.render(key, conversation.language, **{**facts, **values})


# --- starting ---


def start(shipment, source="live", background=False):
    """Open the conversation for this shipment's failure. Safe to call twice."""
    latest = shipment.conversations.first()
    if latest and latest.status == Conversation.OPTED_OUT:
        return latest
    if latest and not latest.last_inbound_at and latest.status == Conversation.ACTIVE:
        return latest  # a retried request must not greet the customer twice
    try:  # another system may have opted the customer out or booked a slot already
        writeback.mirror(shipment, TmsClient(shipment.tenant, background).shipment(shipment.awb))
    except (TmsUnavailable, TmsError) as exc:
        log.warning("starting %s without a fresh TMS read: %s", shipment.awb, exc)
    config = BrandConfig.for_brand(shipment.brand)
    conversation = Conversation.objects.create(
        shipment=shipment, source=source, draft=brain.new_draft(),
        language=language.opening_language(
            shipment.preferred_language, shipment.address.get("city", ""), config.languages
        ),
    )
    if optout.is_opted_out(shipment, source):
        conversation.status, conversation.outcome = Conversation.OPTED_OUT, "opt_out"
        conversation.save(update_fields=["status", "outcome"])
        timeline.record(shipment, "NOT_CONTACTED", "customer has opted out", conversation, "system")
        return conversation
    question = f"open_{shipment.reason_code}"
    if question not in replies.T:
        question = "open_CUSTOMER_NOT_REACHABLE"
    parts = [(f"hello_{config.tone}", {}), (question, {}), ("stop_hint", {})]
    send(conversation, "\n".join(_render(conversation, key, values) for key, values in parts))
    timeline.record(shipment, "CONTACTED", f"{shipment.reason_label} opener in {conversation.get_language_display()}", conversation)
    return conversation


# --- one message at a time ---


@contextmanager
def exclusive(conversation_id, wait=60):
    """Lease on one conversation, so two quick taps on "yes" are handled one after the other.
    A lease (not a DB transaction) because we call the TMS while holding it; it expires if we crash."""
    give_up = time.monotonic() + wait
    while True:
        now = clock.timezone.now()
        taken = (
            Conversation.objects.filter(pk=conversation_id)
            .filter(Q(locked_until__isnull=True) | Q(locked_until__lt=now))
            .update(locked_until=now + timedelta(seconds=120))
        )
        if taken:
            break
        if time.monotonic() > give_up:
            raise TimeoutError("conversation is busy")
        time.sleep(0.1)
    try:
        yield Conversation.objects.select_related("shipment__tenant", "assigned_to").get(pk=conversation_id)
    finally:
        Conversation.objects.filter(pk=conversation_id).update(locked_until=None)


def receive(conversation_id, text):
    """Handle one customer message. Returns the texts we replied with, after any TMS write is done."""
    with exclusive(conversation_id) as conversation:
        last_seen = conversation.messages.last()
        _store(conversation, text[:2000], "customer")
        if optout.is_opted_out(conversation.shipment, conversation.source):
            return []  # they may write to us; we still never answer
        _advance(conversation, text[:2000])
        sent = conversation.messages.exclude(author="customer")
        return [m.text for m in (sent.filter(pk__gt=last_seen.pk) if last_seen else sent)]


def _advance(conversation, text):
    shipment = conversation.shipment
    config = BrandConfig.for_brand(shipment.brand)
    detected = language.detect(text, conversation.language)
    if detected != conversation.language and detected in config.languages:
        conversation.language = detected
        conversation.save(update_fields=["language"])
    if conversation.assigned_to_id:
        # A person has the conversation: stay silent. Only STOP still works.
        if brain.Signals(text).stop:
            _opt_out(conversation)
        else:
            _update(conversation, needs_human=True)
        return

    decision = brain.decide(conversation.draft, text, _context(conversation, config))
    if decision.opt_out:
        return _opt_out(conversation)
    conversation.draft = decision.draft
    conversation.save(update_fields=["draft"])
    if decision.no_attempt and not conversation.no_attempt_claimed:
        _update(conversation, no_attempt_claimed=True)
        timeline.record(shipment, "NO_ATTEMPT_CLAIMED", "customer says the courier never came or called", conversation, "customer")
    if decision.writes:
        return _write_and_report(conversation, decision)
    if decision.say:
        send(conversation, "\n\n".join(_render(conversation, key, values) for key, values in decision.say))
    if decision.handoff:
        hand_to_desk(conversation, decision.handoff)
    elif decision.close:
        if not conversation.outcome:
            _update(conversation, status=Conversation.CLOSED, needs_human=False)
        timeline.record(shipment, "CLOSED_POLITELY", "", conversation)
    elif conversation.status in (Conversation.CLOSED, Conversation.HUMAN):
        _update(conversation, status=Conversation.ACTIVE, needs_human=False)  # they came back


def _context(conversation, config):
    shipment = conversation.shipment
    booked = None
    if shipment.next_attempt_date and shipment.tms_status == "REATTEMPT_SCHEDULED":
        booked = (shipment.next_attempt_date.isoformat(), shipment.next_attempt_slot)
    names = [n for n in shipment.customer_name.split() if len(n) > 1]
    reason = shipment.reason_code if f"open_{shipment.reason_code}" in replies.T else "CUSTOMER_NOT_REACHABLE"
    return brain.Context(
        reason=reason, brand=shipment.brand, amount=shipment.cod_amount,
        is_prepaid=shipment.payment_mode.upper().startswith("PREPAID"),
        city=shipment.address.get("city", ""), allowed=config.allowed_actions, booked=booked,
        check_pincode=lambda pincode: check_pincode(shipment.tenant, pincode),
        classify=(lambda text, asked: llm.classify(text, names, asked, clock.ist_today(), conversation)) if llm.available() else None,
    )


def check_pincode(tenant, pincode):
    """True / False from the TMS (cached for a day), None if it cannot answer."""
    fresh = clock.now() - timedelta(days=1)
    cached = Pincode.objects.filter(pincode=pincode, checked_at__gt=fresh).first()
    if cached:
        return cached.serviceable
    try:
        answer = TmsClient(tenant).pincode(pincode)
    except TmsUnavailable:
        return None
    except TmsError:
        return False
    serviceable = bool(answer.get("valid") and answer.get("serviceable"))
    Pincode.objects.update_or_create(pincode=pincode, defaults={"serviceable": serviceable, "checked_at": clock.now()})
    return serviceable


# --- acting on a yes ---


def _write_and_report(conversation, decision):
    """Carry out the writes in order, then tell the customer what really happened."""
    said = list(decision.say)
    for action, payload in decision.writes:
        row = writeback.execute(writeback.request(conversation.shipment, action, payload, conversation))
        if row.status == WriteBack.DONE:
            mark_outcome(conversation, action)
            said.append(_done_reply(action, payload))
            continue
        if row.status == WriteBack.PENDING:
            said.append(("write_pending", {}))
        else:
            said += _after_rejection(conversation, action, payload, row.error_code)
        break  # never book a delivery to an address that was not saved
    else:
        actions = [action for action, _ in decision.writes]
        booked = conversation.shipment.tms_status == "REATTEMPT_SCHEDULED"
        if actions[-1] in ("address", "prepaid") and not booked:
            said.append(("and_when", {}))
            conversation.draft.update(stage="collect", goal="reattempt", asked="day", optional=True)
            conversation.save(update_fields=["draft"])
    send(conversation, "\n\n".join(_render(conversation, key, values) for key, values in said))
    if conversation.needs_human:
        send(conversation, _render(conversation, "handoff", {}))


def _done_reply(action, payload):
    return f"done_{action}", {"day": payload["date"], "slot": payload["slot"]} if action == "reattempt" else {}


def _after_rejection(conversation, action, payload, code):
    """The TMS said a definite no. Fix what the customer can fix, hand the rest to the desk."""
    draft = conversation.draft
    if code in ("NOT_SERVICEABLE", "BAD_PINCODE"):
        draft.pop("pincode", None)
        draft.update(stage="collect", goal="address", asked="pincode")
        reply = [("unserviceable" if code == "NOT_SERVICEABLE" else "bad_pincode", {"pincode": payload["pincode"]})]
    elif code in ("SUNDAY", "BAD_DATE"):
        better = schedule.nearest_open_day(schedule.as_date(payload["date"]), payload["slot"])
        draft.update(stage="confirm", goal="reattempt", day=better.isoformat(), slot=payload["slot"])
        reply = [("no_sunday" if code == "SUNDAY" else "too_far", {}), ("offer_instead", {"day": better, "slot": payload["slot"]})]
    else:
        hand_to_desk(conversation, f"TMS rejected {action}: {code}")
        return []
    conversation.save(update_fields=["draft"])
    return reply


def mark_outcome(conversation, action, by="agent"):
    # An address fix or a payment switch followed by a booking counts as the first outcome;
    # a return or a new plan replaces whatever was there.
    outcome = conversation.outcome
    if action in ("rto", "reattempt") and outcome in ("", "rto", "reattempt"):
        outcome = action
    elif action == "rto" or not outcome or outcome == "rto":
        outcome = action
    _update(
        conversation, outcome=outcome, status=Conversation.RESOLVED,
        resolved_at=conversation.resolved_at or clock.now(), needs_human=False,
    )


def _opt_out(conversation):
    """Say goodbye once, then block every future message. Our own list is written before the TMS call,
    so the customer is protected even if the TMS is down."""
    if conversation.status != Conversation.OPTED_OUT:
        send(conversation, _render(conversation, "opted_out", {}))
    optout.add(conversation.shipment, conversation.source)
    _update(
        conversation, status=Conversation.OPTED_OUT, outcome=conversation.outcome or "opt_out",
        resolved_at=conversation.resolved_at or clock.now(), needs_human=False, assigned_to=None,
    )
    writeback.execute(writeback.request(conversation.shipment, "opt_out", {}, conversation))


def _update(conversation, **fields):
    for name, value in fields.items():
        setattr(conversation, name, value)
    conversation.save(update_fields=list(fields))


# --- the desk ---


def hand_to_desk(conversation, reason):
    _update(conversation, needs_human=True, handoff_reason=reason[:120], status=Conversation.HUMAN)
    timeline.record(conversation.shipment, "HANDED_TO_DESK", reason, conversation)


def take_over(conversation_id, user):
    with exclusive(conversation_id) as conversation:
        _update(conversation, assigned_to=user, needs_human=False, status=Conversation.HUMAN)
        timeline.record(conversation.shipment, "TAKEN_OVER", "agent paused", conversation, user.username)
        return conversation


def release(conversation_id, user):
    with exclusive(conversation_id) as conversation:
        status = Conversation.RESOLVED if conversation.outcome else Conversation.ACTIVE
        _update(conversation, assigned_to=None, needs_human=False, handoff_reason="", status=status)
        timeline.record(conversation.shipment, "RELEASED", "agent resumes", conversation, user.username)
        return conversation


def desk_message(conversation_id, user, text):
    with exclusive(conversation_id) as conversation:
        if conversation.assigned_to_id != user.id:
            raise PermissionError("Take over the conversation first.")
        message = send(conversation, text[:2000], "desk")
        if not message:
            raise PermissionError("This customer has opted out. No message was sent.")
        _update(conversation, needs_human=False)
        return message


def desk_write(conversation_id, user, action, payload):
    """The desk uses the same outbox as the agent, so people cannot double-book either."""
    with exclusive(conversation_id) as conversation:
        if conversation.assigned_to_id != user.id:
            raise PermissionError("Take over the conversation first.")
        row = writeback.execute(
            writeback.request(conversation.shipment, action, payload, conversation, requested_by=user.username)
        )
        if row.status == WriteBack.DONE:
            mark_outcome(conversation, action)
            key, values = _done_reply(action, payload)
            send(conversation, _render(conversation, key, values), "desk")
        return row


# --- called by the worker ---


def remind(conversation_id):
    """The one reminder. Re-checks under the lease that the customer is still silent."""
    with exclusive(conversation_id) as conversation:
        if conversation.reminder_sent_at or conversation.status != Conversation.ACTIVE or conversation.assigned_to_id:
            return False
        if send(conversation, _render(conversation, "reminder", {})):
            _update(conversation, reminder_sent_at=clock.now())
            timeline.record(conversation.shipment, "REMINDER_SENT", "only one is ever sent", conversation)
        return True


def finish_pending(row):
    """Retry a parked write. If it lands now, tell the customer, as promised."""
    if not row.conversation_id:
        return writeback.execute(row, background=True)
    with exclusive(row.conversation_id) as conversation:
        row = WriteBack.objects.select_related("shipment__tenant", "conversation").get(pk=row.pk)
        if row.status != WriteBack.PENDING:
            return row
        writeback.execute(row, background=True)
        if row.action == "opt_out":
            return row
        conversation.refresh_from_db()
        if row.status == WriteBack.DONE:
            mark_outcome(conversation, row.action)
            key, values = _done_reply(row.action, row.payload)
            send(conversation, _render(conversation, key, values))
        elif row.status == WriteBack.FAILED:
            hand_to_desk(conversation, f"TMS rejected {row.action}: {row.error_code}")
        return row
