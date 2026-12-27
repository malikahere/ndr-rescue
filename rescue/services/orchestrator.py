"""Runs conversations: stores messages, asks the brain, performs TMS writes, answers the customer."""
import logging
import re
from contextlib import contextmanager
from datetime import timedelta

from django.conf import settings
from django.urls import reverse

from .. import clock
from ..agent import brain, language, llm, picker, replies, schedule, speech
from ..agent.signals import promises_something, wants_to_stop
from ..models import BrandConfig, Conversation, Message, Pincode, Shipment, WriteBack
from ..tms import TmsClient, TmsError, TmsUnavailable
from . import lease, nudge, optout, queue, timeline, writeback

log = logging.getLogger(__name__)

# --- messages ---


def send(conversation, text, author="agent", spoken=""):
    """The only way a message leaves the system. Refuses to write to an opted-out customer.
    To move from the web chat to WhatsApp, this is the function to extend."""
    if not text.strip():
        return None
    if optout.is_opted_out(conversation.shipment, conversation.source):
        log.warning("blocked a message to an opted-out customer, conversation %s", conversation.pk)
        return None
    return _store(conversation, text, author, spoken)


def _store(conversation, text, author, spoken=""):
    message = Message.objects.create(conversation=conversation, author=author, text=text, speech=spoken)
    nudge.wake_worker()
    _update(conversation, **{"last_inbound_at" if author == "customer" else "last_outbound_at": message.created_at})
    who = {"customer": ("MESSAGE_RECEIVED", "customer"), "agent": ("MESSAGE_SENT", "agent"), "desk": ("MESSAGE_SENT", "desk")}
    kind, actor = who[author]
    timeline.record(conversation.shipment, kind, "", conversation, actor)  # the text stays in the chat only
    return message


def _render(conversation, key, values=None, render=replies.render):
    shipment = conversation.shipment
    config = BrandConfig.for_shipment(shipment)
    facts = {
        "name": shipment.first_name, "brand": shipment.brand, "item": shipment.item, "amount": shipment.cod_amount,
        "payment": "COD" if shipment.payment_mode == "COD" else "online",
        "support": config.support_contact or "support@dellivery.example",
        "link": shipment.payment_link,
    }
    return render(key, conversation.language, **{**facts, **(values or {})})


def _spoken(conversation, said):
    """The same message for a voice call."""
    return "\n".join(filter(None, (_render(conversation, key, values, speech.render) for key, values in said)))


def _say(conversation, said, author="agent"):
    said = list(said)
    text = "\n\n".join(_render(conversation, key, values) for key, values in said)
    return send(conversation, text, author, _spoken(conversation, said))


def _update(conversation, **fields):
    for name, value in fields.items():
        setattr(conversation, name, value)
    conversation.save(update_fields=list(fields))


@contextmanager
def exclusive(conversation_id, wait=30):
    """The conversation, fresh from the database, while holding its shipment's lease."""
    shipment_id = Conversation.objects.values_list("shipment_id", flat=True).get(pk=conversation_id)
    with lease.hold(shipment_id, wait):
        yield Conversation.objects.select_related("shipment__tenant", "assigned_to").get(pk=conversation_id)


# --- starting ---


def start(shipment, source="live", background=False, trust_mirror=False):
    """Open the conversation for this shipment's latest failure. Safe to call twice: a retried request
    gets the same conversation, not a second greeting. trust_mirror skips the TMS read when the caller
    has just seen the shipment there."""
    with lease.hold(shipment.pk):
        shipment = Shipment.objects.select_related("tenant").get(pk=shipment.pk)
        latest = shipment.conversations.first()
        if latest and latest.started_at >= shipment.attempted_at and latest.status in (
            Conversation.OPTED_OUT, Conversation.ACTIVE, Conversation.HUMAN
        ):
            return latest
        if not trust_mirror:
            try:  # another system may have opted the customer out or booked a slot already
                writeback.mirror(shipment, TmsClient(shipment.tenant, background).shipment(shipment.awb))
            except (TmsUnavailable, TmsError) as exc:
                if source == "live":
                    raise  # we could not check consent, so do not write; the next round tries again
                log.warning("starting %s without a fresh TMS read: %s", shipment.awb, exc)
        return _open(shipment, source)


def _open(shipment, source):
    config = BrandConfig.for_shipment(shipment)
    conversation = Conversation.objects.create(
        shipment=shipment, source=source, draft=brain.new_draft(),
        language=language.opening_language(shipment.preferred_language, shipment.address.get("city", ""), config.languages),
    )
    if optout.is_opted_out(shipment, source):
        _update(conversation, status=Conversation.OPTED_OUT, outcome="opt_out")
        timeline.record(shipment, "NOT_CONTACTED", "customer has opted out", conversation, "system")
        return conversation
    opening, draft = brain.opening(_context(conversation, config))
    _update(conversation, draft=draft)
    lines = [(f"hello_{config.tone}", {}), *opening, ("stop_hint", {})]
    send(conversation, "\n".join(_render(conversation, key, values) for key, values in lines), spoken=_spoken(conversation, lines))
    timeline.record(shipment, "CONTACTED", f"{shipment.reason_label}, in {conversation.get_language_display()}", conversation)
    return conversation


# --- the customer writes ---


def clean(text):
    """Drop half emojis and NUL bytes, which databases refuse."""
    return str(text).encode("utf-8", "ignore").decode().replace("\x00", "").strip()


def receive(conversation_id, text, by_voice=False):
    """Handle one customer message. Returns the texts we replied with, after any TMS write is done."""
    text = clean(text)
    conversation = Conversation.objects.select_related("shipment__tenant").get(pk=conversation_id)
    # Stored before we wait for the lease: a customer's words are never lost, and STOP counts at once.
    inbound = _store(conversation, text[:2000], "customer")
    if optout.is_opted_out(conversation.shipment, conversation.source):
        return []  # they may write to us; we still never answer
    stop = wants_to_stop(text)
    with exclusive(conversation_id) as conversation:
        if optout.is_opted_out(conversation.shipment, conversation.source):
            return []
        _follow_language(conversation, text, by_voice)
        if stop:
            _opt_out(conversation)
        else:
            _advance(conversation, text[:2000])
        ours = conversation.messages.filter(pk__gt=inbound.pk).exclude(author="customer")
        return list(ours.values_list("text", flat=True))


def _follow_language(conversation, text, by_voice=False):
    detected = language.detect(text, conversation.language)
    if by_voice and (conversation.language, detected) == ("hinglish", "hi"):
        return  # speech recognition writes all Hindi in Devanagari; the customer did not choose that script
    if by_voice and detected == "hi" and conversation.language != "hi" and re.search(r"[A-Za-z]{2}", text):
        detected = "hinglish"  # "कल evening में": both languages in one sentence
    if detected != conversation.language and detected in BrandConfig.for_shipment(conversation.shipment).languages:
        _update(conversation, language=detected)


def _advance(conversation, text):
    shipment = conversation.shipment
    config = BrandConfig.for_shipment(shipment)
    if conversation.assigned_to_id:
        return _update(conversation, needs_human=True)  # a person has the chat: the agent stays silent

    decision = brain.decide(conversation.draft, text, _context(conversation, config))
    if decision.opt_out:  # only the LLM fallback gets here; the rules already ran in receive()
        return _opt_out(conversation)
    _update(conversation, draft=decision.draft)
    if decision.no_attempt and not conversation.no_attempt_claimed:
        _update(conversation, no_attempt_claimed=True)
        timeline.record(shipment, "NO_ATTEMPT_CLAIMED", "customer says the courier never came or called", conversation, "customer")
    if decision.writes:
        timeline.record(shipment, "CUSTOMER_CONFIRMED", " + ".join(a for a, _ in decision.writes), conversation, "customer")
        rows = writeback.plan(shipment, decision.writes, conversation)
        writeback.run(shipment)
        return _report(conversation, rows, decision.say)
    if decision.say:
        _say(conversation, decision.say)
    if decision.handoff:
        hand_to_desk(conversation, decision.handoff)
    elif decision.close:
        if conversation.status == Conversation.ACTIVE and not conversation.outcome:
            _update(conversation, status=Conversation.CLOSED)
        timeline.record(shipment, "CLOSED_POLITELY", "", conversation)
    elif conversation.status == Conversation.CLOSED or conversation.handoff_reason == queue.SILENT:
        # They came back. Someone who asked for a person stays in the desk's queue.
        _update(conversation, status=Conversation.ACTIVE, needs_human=False, handoff_reason="")


def _context(conversation, config):
    shipment = conversation.shipment
    booked = None
    if shipment.next_attempt_date and shipment.tms_status == "REATTEMPT_SCHEDULED":
        booked = (shipment.next_attempt_date.isoformat(), shipment.next_attempt_slot)
    names = [n for n in shipment.customer_name.split() if len(n) > 1]
    known = shipment.reason_code in brain.REASONS
    return brain.Context(
        reason=shipment.reason_code if known else "CUSTOMER_NOT_REACHABLE", brand=shipment.brand,
        amount=shipment.cod_amount, payment=shipment.payment_mode.upper(), city=shipment.address.get("city", ""),
        allowed=config.allowed_actions, booked=booked, returning=shipment.tms_status.startswith("RTO"),
        has_link=bool(shipment.payment_link),
        check_pincode=lambda pincode: check_pincode(shipment.tenant, pincode),
        classify=(lambda text, asked: llm.classify(text, names, asked, clock.ist_today(), conversation)) if llm.available() else None,
    )


def would_confirm(conversation, text):
    """Would these words make the agent write to the TMS? Asked, not done. On a call, a yes that came before
    the customer heard the whole plan is no consent."""
    if conversation.assigned_to_id:
        return False
    context = _context(conversation, BrandConfig.for_shipment(conversation.shipment))
    context.classify = context.check_pincode = None  # no network for a question we ask ourselves
    return bool(brain.decide(conversation.draft, text, context).writes)


def day_options(conversation):
    """The days and times this customer can tap, or None when the agent is not asking for one."""
    shipment = conversation.shipment
    if conversation.assigned_to_id or optout.is_opted_out(shipment, conversation.source):
        return None  # a person has the chat, or they said STOP
    config = BrandConfig.for_shipment(shipment)
    return picker.build(conversation.draft, _context(conversation, config), conversation.language)


def check_pincode(tenant, pincode):
    """True / False from the TMS (cached for a day), None if it cannot answer."""
    cached = Pincode.objects.filter(pincode=pincode, checked_at__gt=clock.now() - timedelta(days=1)).first()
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


# --- after a yes ---


def _report(conversation, rows, said=(), author="agent"):
    """Tell the customer what really happened to the writes they confirmed, never what we hoped."""
    said, shipment, handoff = list(said), conversation.shipment, ""
    for row in rows:
        row.refresh_from_db()
        if row.status == WriteBack.DONE:
            mark_outcome(conversation, row.action)
            values = {"day": row.payload["date"], "slot": row.payload["slot"]} if row.action == "reattempt" else {}
            said.append((f"done_{row.action}", values))
            continue
        if row.status == WriteBack.PENDING:
            said.append(("write_pending", {}))
        elif row.error_code == "OPTED_OUT":  # they opted out somewhere else
            return _opted_out_elsewhere(conversation)
        elif row.status == WriteBack.FAILED:
            fix = _fix_rejection(conversation, row)
            said += fix
            handoff = "" if fix else f"TMS rejected {row.action}: {row.error_code}"
        break
    else:
        if rows[-1].action in ("address", "prepaid") and shipment.tms_status != "REATTEMPT_SCHEDULED":
            said.append(("and_when", {}))
            conversation.draft.update(stage="collect", goal="reattempt", asked="day", optional=True)
            _update(conversation, draft=conversation.draft)
    if handoff:
        said.append(("handoff", {}))
        _update(conversation, draft={**conversation.draft, "handed_over": True})
        hand_to_desk(conversation, handoff)
    return _say(conversation, said, author)


def _fix_rejection(conversation, row):
    """The TMS said a definite no. Ask the customer when they can fix it; [] means the desk must."""
    draft, payload, reply = conversation.draft, row.payload, []
    if row.error_code in ("NOT_SERVICEABLE", "BAD_PINCODE"):
        draft.pop("pincode", None)
        draft.update(stage="collect", goal="address", asked="pincode")
        reply = [("unserviceable" if row.error_code == "NOT_SERVICEABLE" else "bad_pincode", {"pincode": payload["pincode"]})]
    elif row.error_code in ("SUNDAY", "BAD_DATE"):
        better = schedule.nearest_open_day(schedule.as_date(payload["date"]), payload["slot"])
        draft.update(stage="confirm", goal="reattempt", day=better.isoformat(), slot=payload["slot"])
        reply = [("no_sunday" if row.error_code == "SUNDAY" else "too_far", {}), ("offer_instead", {"day": better, "slot": payload["slot"]})]
    _update(conversation, draft=draft)
    return reply


def mark_outcome(conversation, action):
    """An address fix or a payment switch is only half a rescue: the conversation stays open, with its
    reminder and hand-over, until a delivery is booked or the parcel is returned."""
    finished = action in ("reattempt", "rto") or conversation.shipment.tms_status == "REATTEMPT_SCHEDULED"
    keep = conversation.outcome in ("address", "prepaid") and action == "reattempt"
    fields = {"outcome": conversation.outcome if keep else action, "needs_human": False, "handoff_reason": ""}
    if finished:
        fields.update(status=Conversation.RESOLVED, resolved_at=conversation.resolved_at or clock.now())
    elif not conversation.assigned_to_id:
        fields["status"] = Conversation.ACTIVE
    if conversation.assigned_to_id and "status" in fields:
        fields.pop("status")  # the desk ends the chat by handing it back
    _update(conversation, **fields)


# --- STOP ---


def _opt_out(conversation):
    """Say goodbye once, then block every future message. Our own list is written before the TMS call,
    so the customer is protected even if the TMS is down."""
    shipment = conversation.shipment
    _say(conversation, [("opted_out", {})])
    optout.add(shipment, conversation.source)
    _close_opted_out(conversation)
    shipment.writebacks.filter(status=WriteBack.PENDING).update(status=WriteBack.SUPERSEDED, finished_at=clock.now())
    writeback.plan(shipment, [("opt_out", {})], conversation)
    writeback.run(shipment)
    # The same person's other parcels: close those chats now, and let the worker tell the TMS.
    for other in optout.other_shipments(shipment, conversation.source):
        for chat in other.conversations.exclude(status=Conversation.OPTED_OUT):
            _close_opted_out(chat)
        writeback.plan(other, [("opt_out", {})])


def _close_opted_out(conversation):
    _update(
        conversation, status=Conversation.OPTED_OUT, outcome=conversation.outcome or "opt_out",
        needs_human=False, handoff_reason="", assigned_to=None,
    )


def _opted_out_elsewhere(conversation):
    optout.add(conversation.shipment, conversation.source)
    _close_opted_out(conversation)
    timeline.record(conversation.shipment, "OPTED_OUT", "the TMS says this customer opted out", conversation, "TMS")


# --- the desk ---


def hand_to_desk(conversation, reason):
    # Asking twice must not send anyone to the back of the queue, so only the first one starts the clock.
    kind = "ASKED_AGAIN" if queue.customer_waits(conversation) else "HANDED_TO_DESK"
    _update(conversation, needs_human=True, handoff_reason=reason[:120], status=Conversation.HUMAN)
    timeline.record(conversation.shipment, kind, reason, conversation)


def take_over(conversation_id, user):
    with exclusive(conversation_id) as conversation:
        if conversation.status == Conversation.OPTED_OUT:
            raise PermissionError("This customer has opted out.")
        if conversation.assigned_to and conversation.assigned_to != user and not user.is_staff:
            raise PermissionError(f"{conversation.assigned_to.username} has this conversation. A lead can take it.")
        _update(conversation, assigned_to=user, needs_human=False, status=Conversation.HUMAN)
        timeline.record(conversation.shipment, "TAKEN_OVER", "agent paused", conversation, user.username)


def release(conversation_id, user):
    with exclusive(conversation_id) as conversation:
        _require_holder(conversation, user)
        status = Conversation.RESOLVED if conversation.resolved_at else Conversation.ACTIVE
        draft = {key: value for key, value in conversation.draft.items() if key != "handed_over"}  # the person has replied
        _update(conversation, assigned_to=None, needs_human=False, handoff_reason="", status=status, draft=draft)
        timeline.record(conversation.shipment, "RELEASED", "agent resumes", conversation, user.username)


def _require_holder(conversation, user):
    if conversation.status == Conversation.OPTED_OUT:
        raise PermissionError("This customer has opted out. Nothing was sent.")
    if conversation.assigned_to_id != user.id:
        raise PermissionError("Take over the conversation first.")


def desk_message(conversation_id, user, text):
    text = clean(text)[:2000]
    with exclusive(conversation_id) as conversation:
        _require_holder(conversation, user)
        if promises_something(text):
            timeline.record(conversation.shipment, "PROMISE_BLOCKED", "desk message not sent", conversation, user.username)
            raise PermissionError("Not sent: it reads like an offer of a discount, a refund or something free. Brands bill us for those.")
        send(conversation, text, "desk")
        _update(conversation, needs_human=False)


def desk_write(conversation_id, user, action, payload):
    """The desk uses the same outbox as the agent, so people cannot double-book either."""
    with exclusive(conversation_id) as conversation:
        _require_holder(conversation, user)
        rows = writeback.plan(conversation.shipment, [(action, payload)], conversation, user.username)
        writeback.run(conversation.shipment)
        rows[0].refresh_from_db()
        if rows[0].status == WriteBack.DONE:
            _report(conversation, rows, author="desk")
        elif rows[0].error_code == "OPTED_OUT":
            _opted_out_elsewhere(conversation)
        return rows[0]


# --- called by the worker ---


def remind(conversation_id):
    """The one reminder. Re-checks under the lease that the customer is still silent."""
    with exclusive(conversation_id, wait=0) as conversation:
        if conversation.reminder_sent_at or not _is_silent(conversation):
            return False
        key = "reminder_slot" if conversation.outcome else "reminder"
        text = _render(conversation, key)
        if settings.SITE_URL and conversation.source != "eval":
            text += "\n" + _render(conversation, "call_link", {"url": settings.SITE_URL + reverse("call", args=[conversation.pk])})
        if not send(conversation, text, spoken=_spoken(conversation, [(key, {})])):
            _close_opted_out(conversation)
            return False
        _update(conversation, reminder_sent_at=clock.now())
        timeline.record(conversation.shipment, "REMINDER_SENT", "only one is ever sent", conversation)
        return True


def give_up_waiting(conversation_id):
    """Still silent after the reminder: the desk decides."""
    with exclusive(conversation_id, wait=0) as conversation:
        if not conversation.reminder_sent_at or not _is_silent(conversation):
            return False
        hand_to_desk(conversation, f"{conversation.get_outcome_display()} {queue.NO_SLOT}" if conversation.outcome else queue.SILENT)
        return True


def _is_silent(conversation):
    """The agent is in charge and we spoke last."""
    return (
        conversation.status == Conversation.ACTIVE and not conversation.assigned_to_id and not conversation.needs_human
        and (not conversation.last_inbound_at or conversation.last_inbound_at <= conversation.last_outbound_at)
    )


def finish_parked(shipment):
    """Retry the waiting writes of one shipment and keep our word: tell the customer how it ended."""
    with lease.hold(shipment.pk, wait=0):
        shipment = Shipment.objects.select_related("tenant").get(pk=shipment.pk)
        waiting = list(shipment.writebacks.filter(status=WriteBack.PENDING).select_related("conversation"))
        writeback.run(shipment, background=True)
        for row in waiting:
            row.refresh_from_db()
        settled = [row for row in waiting if row.status != WriteBack.PENDING and row.action != "opt_out" and row.conversation_id]
        if settled:
            conversation = Conversation.objects.select_related("shipment__tenant").get(pk=settled[-1].conversation_id)
            conversation.shipment = shipment
            if conversation.status != Conversation.OPTED_OUT and not conversation.assigned_to_id:
                _report(conversation, settled)  # with a person in the chat, the timeline entry is enough
        return not any(row.status == WriteBack.PENDING for row in waiting)
