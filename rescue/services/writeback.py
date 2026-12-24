"""Exactly-once writes to a TMS that drops responses.

Three layers, each enough on its own for the common case:
1. Outbox: the WriteBack row (with its Idempotency-Key) is committed before the first HTTP call.
2. Same key on every retry, so the TMS replays instead of booking again.
3. Read-back: after an ambiguous failure we re-read the shipment first. If the change is already
   there we stop, and never send the write a second time.
"""
import hashlib
import json
import logging
from datetime import date, timedelta

from django.db import IntegrityError, transaction

from .. import clock
from ..models import WriteBack
from ..tms import TmsClient, TmsError, TmsUnavailable
from . import timeline

log = logging.getLogger(__name__)

ENDPOINTS = {
    "reattempt": "reattempt",
    "address": "address",
    "prepaid": "payment-mode",
    "rto": "rto",
    "opt_out": "opt-out",
}
# Actions that overwrite each other. "Same as last time" is judged inside a group, so
# evening -> morning -> evening is three real changes, but evening -> evening is one.
GROUPS = {"reattempt": "plan", "rto": "plan", "address": "address", "prepaid": "payment", "opt_out": "consent"}
EVENTS = {
    "reattempt": "REATTEMPT_SCHEDULED",
    "address": "ADDRESS_UPDATED",
    "prepaid": "PREPAID_LINK_CREATED",
    "rto": "RTO_CONFIRMED",
    "opt_out": "OPTED_OUT",
}


def request(shipment, action, payload, conversation=None, requested_by="agent"):
    """Create the outbox row, or return the existing one if this exact change is already in place."""
    same_group = [a for a, group in GROUPS.items() if group == GROUPS[action]]
    history = shipment.writebacks.filter(action__in=same_group).exclude(status=WriteBack.FAILED)
    last = history.last()
    if last and last.action == action and _essence(last) == _essence_of(action, payload):
        timeline.record(shipment, "DUPLICATE_SKIPPED", f"{action} already requested", conversation, requested_by)
        return last
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:12]
    key = f"ndr-rescue:{shipment.awb}:{action}:{shipment.writebacks.count() + 1}:{digest}"
    try:
        with transaction.atomic():
            return WriteBack.objects.create(
                shipment=shipment, conversation=conversation, action=action, payload=payload,
                idempotency_key=key, requested_by=requested_by,
            )
    except IntegrityError:  # two identical requests raced; the unique key let one through
        return WriteBack.objects.get(idempotency_key=key)


def _essence(writeback):
    return _essence_of(writeback.action, writeback.payload)


def _essence_of(action, payload):
    """What makes two writes the same change. The courier note does not."""
    return {k: v for k, v in payload.items() if k not in ("note", "reason")}


def execute(writeback, background=False):
    """Drive one outbox row to done or failed. Leaves it pending if the TMS stays unreachable;
    the worker picks it up again with the same key."""
    if writeback.status != WriteBack.PENDING:
        return writeback
    shipment = writeback.shipment
    if writeback.conversation and writeback.conversation.source == "simulated":
        background = True  # played-back customers must not use up a real customer's rate budget
    client = TmsClient(shipment.tenant, background)
    path = f"/v1/shipments/{shipment.awb}/{ENDPOINTS[writeback.action]}"
    deadline, attempt = client.deadline(), 0
    # A row that was tried before (crash, earlier outage) may already have landed: look before writing.
    ambiguous = writeback.attempts > 0
    while True:
        if ambiguous:
            state = _read_back(client, writeback, deadline)
            if state:
                return _finish(writeback, state, "readback")
        WriteBack.objects.filter(pk=writeback.pk).update(attempts=writeback.attempts + 1)
        writeback.attempts += 1
        try:
            response = client.once("POST", path, deadline, key=writeback.idempotency_key, json=writeback.payload)
        except TmsError as exc:
            return _fail(writeback, exc.code)
        except TmsUnavailable as exc:
            log.warning("write %s attempt %s ambiguous: %s", writeback.idempotency_key, writeback.attempts, exc)
            ambiguous = True
            if not client.pause(attempt, deadline):
                return _park(writeback)
            attempt += 1
            continue
        if response.data.get("awb") != shipment.awb:
            # Would mean the key collided with another shipment's. Never report that as success.
            return _fail(writeback, "WRONG_SHIPMENT_REPLAYED")
        replayed = response.headers.get("Idempotent-Replay") == "true"
        return _finish(writeback, response.data, "replay" if replayed else "response")


def _read_back(client, writeback, deadline):
    try:
        state = client.once("GET", f"/v1/shipments/{writeback.shipment.awb}", deadline).data
    except (TmsUnavailable, TmsError):
        return None  # still unknown; the idempotency key protects the retry
    return state if matches(state, writeback.action, writeback.payload) else None


def matches(state, action, payload):
    """Does the TMS already show the change we want?"""
    if action == "reattempt":
        planned = state.get("next_attempt") or {}
        return (planned.get("date"), planned.get("slot")) == (payload["date"], payload["slot"])
    if action == "address":
        current = state.get("address") or {}
        return all((current.get(k) or "") == (payload.get(k) or "") for k in ("line1", "landmark", "pincode"))
    if action == "prepaid":
        return str(state.get("payment_mode", "")).upper().startswith("PREPAID")
    if action == "rto":
        return str(state.get("status", "")).startswith("RTO")
    return bool(state.get("opted_out"))


def _finish(writeback, state, confirmed_by):
    shipment = writeback.shipment
    mirror(shipment, state)
    writeback.status, writeback.confirmed_by = WriteBack.DONE, confirmed_by
    writeback.finished_at = clock.now()
    writeback.save(update_fields=["status", "confirmed_by", "finished_at"])
    how = {"response": "", "replay": " (retry deduped by TMS)", "readback": " (response lost, confirmed by re-reading)"}
    timeline.record(
        shipment, EVENTS[writeback.action], describe(writeback) + how[confirmed_by],
        writeback.conversation, writeback.requested_by,
    )
    return writeback


def _fail(writeback, code):
    writeback.status, writeback.error_code, writeback.finished_at = WriteBack.FAILED, code, clock.now()
    writeback.save(update_fields=["status", "error_code", "finished_at"])
    timeline.record(
        writeback.shipment, "TMS_REJECTED", f"{writeback.action}: {code}", writeback.conversation, writeback.requested_by
    )
    return writeback


def _park(writeback):
    minutes = min(30, 2 ** min(writeback.attempts // 4, 5))
    writeback.next_try_at = clock.now() + timedelta(minutes=minutes)
    writeback.save(update_fields=["next_try_at"])
    timeline.record(
        writeback.shipment, "TMS_WRITE_PENDING", f"{writeback.action}: TMS unreachable, will retry",
        writeback.conversation, writeback.requested_by,
    )
    return writeback


def describe(writeback):
    p = writeback.payload
    return {
        "reattempt": lambda: f"{p['date']} {p['slot']}",
        "address": lambda: f"new address, pincode {p['pincode']}",
        "prepaid": lambda: "customer will pay online",
        "rto": lambda: p.get("reason", ""),
        "opt_out": lambda: "customer asked us to stop",
    }[writeback.action]()


def mirror(shipment, state):
    """Copy what the TMS says into our row, so the console never shows our guess."""
    planned = state.get("next_attempt") or {}
    shipment.tms_status = state.get("status", shipment.tms_status)
    shipment.payment_mode = state.get("payment_mode", shipment.payment_mode)
    shipment.payment_link = state.get("payment_link") or shipment.payment_link
    shipment.next_attempt_date = date.fromisoformat(planned["date"]) if planned.get("date") else None
    shipment.next_attempt_slot = planned.get("slot", "")
    shipment.opted_out = shipment.opted_out or bool(state.get("opted_out"))
    shipment.address = state.get("address") or shipment.address
    if "timeline" in state:
        shipment.tms_timeline = state["timeline"]
    shipment.save()
