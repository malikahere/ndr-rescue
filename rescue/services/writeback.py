"""Exactly-once writes to a TMS that drops responses.

The outbox rows of a shipment are planned and sent under its lease, oldest first, and a newer decision
cancels an older one that is still waiting. Three layers, each enough on its own for the common case:
1. Outbox: the WriteBack row (with its Idempotency-Key) is committed before the first HTTP call.
2. Same key on every retry, so the TMS replays instead of booking again.
3. Read-back: after an ambiguous failure we re-read the shipment first. If the change is already
   there we stop, and never send the write a second time.
"""
import logging
import uuid
from datetime import date, timedelta

from django.db import transaction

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


def plan(shipment, steps, conversation=None, requested_by="agent"):
    """Write the outbox rows for one decision, e.g. [("address", {...}), ("reattempt", {...})].
    Must run under the shipment's lease. Nothing is sent yet; call run() next."""
    batch, rows = uuid.uuid4().hex, []
    with transaction.atomic():
        for action, payload in steps:
            rows.append(_plan_one(shipment, action, payload, conversation, requested_by, batch))
    return rows


def _plan_one(shipment, action, payload, conversation, requested_by, batch):
    group = shipment.writebacks.filter(action__in=[a for a, g in GROUPS.items() if g == GROUPS[action]])
    last = group.exclude(status__in=[WriteBack.FAILED, WriteBack.SUPERSEDED]).last()
    same_as_last = last and last.action == action and _essence(last.payload) == _essence(payload)
    # Trust "we already did this" only while the TMS still shows it; someone else may have changed it.
    in_place = matches(_mirrored(shipment), action, payload) if action != "opt_out" else same_as_last
    if same_as_last and (last.status == WriteBack.PENDING or in_place):
        timeline.record(shipment, "DUPLICATE_SKIPPED", f"{action} already requested", conversation, requested_by)
        return last
    # The customer changed their mind while an older write was waiting: the older one must never run.
    cancelled = group.filter(status=WriteBack.PENDING).update(status=WriteBack.SUPERSEDED, finished_at=clock.now())
    # A cancelled write may still have landed unseen, so after one we always write, never assume.
    done = in_place and action != "opt_out" and not cancelled
    row = WriteBack.objects.create(
        shipment=shipment, conversation=conversation, action=action, payload=payload, batch=batch,
        # The TMS remembers keys per tenant, so the key names the shipment. The random part makes every
        # decision a new key, while all retries of this row share it.
        idempotency_key=f"ndr-rescue:{shipment.awb}:{action}:{uuid.uuid4().hex}",
        requested_by=requested_by,
        **({"status": WriteBack.DONE, "confirmed_by": "already", "finished_at": clock.now()} if done else {}),
    )
    if done:
        timeline.record(shipment, "DUPLICATE_SKIPPED", f"{action}: the TMS already shows this", conversation, requested_by)
    return row


def _essence(payload):
    """What makes two writes the same change. The courier note does not."""
    return {k: v for k, v in payload.items() if k not in ("note", "reason")}


def run(shipment, background=False):
    """Send this shipment's waiting writes, oldest first. Stops at the first one that cannot be settled:
    a delivery must not be booked before the new address is in."""
    failed = set()
    for row in shipment.writebacks.filter(status=WriteBack.PENDING).order_by("id").select_related("conversation"):
        if row.batch in failed:
            continue
        row.shipment = shipment  # share one object, so each step sees the previous step's mirror
        execute(row, background)
        if row.status == WriteBack.PENDING:
            break
        if row.status == WriteBack.FAILED:
            failed.add(row.batch)
            shipment.writebacks.filter(batch=row.batch, status=WriteBack.PENDING).update(
                status=WriteBack.FAILED, error_code="EARLIER_STEP_FAILED", finished_at=clock.now()
            )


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
            if state and matches(state, writeback.action, writeback.payload):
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
        if response.headers.get("Idempotent-Replay") == "true":
            # A replay shows the shipment as it was back then, so mirror a fresh read if we can get one.
            state = _read_back(client, writeback, deadline)
            if writeback.error_code == "UNCONFIRMED" and state and not matches(state, writeback.action, writeback.payload):
                return _fail(writeback, "NOT_SAVED")
            return _finish(writeback, state or response.data, "replay")
        if matches(response.data, writeback.action, writeback.payload):
            return _finish(writeback, response.data, "response")
        # The TMS said "ok" but its answer does not show our change. Look before we tell the customer.
        log.error("write %s: the TMS accepted it but does not show it", writeback.idempotency_key)
        state = _read_back(client, writeback, deadline)
        if state is None:
            WriteBack.objects.filter(pk=writeback.pk).update(error_code="UNCONFIRMED")
            return _park(writeback)  # cannot look now; the worker reads it back later, with the same key
        if matches(state, writeback.action, writeback.payload):
            return _finish(writeback, state, "readback")
        return _fail(writeback, "NOT_SAVED")  # goes to the desk


def _read_back(client, writeback, deadline):
    try:
        state = client.once("GET", f"/v1/shipments/{writeback.shipment.awb}", deadline).data
    except (TmsUnavailable, TmsError):
        return None  # still unknown; the idempotency key protects the retry
    return state


def _mirrored(shipment):
    """Our last copy of the TMS state, in the TMS's own shape."""
    day = shipment.next_attempt_date
    return {
        "status": shipment.tms_status, "payment_mode": shipment.payment_mode, "address": shipment.address,
        "opted_out": shipment.opted_out,
        "next_attempt": {"date": day.isoformat(), "slot": shipment.next_attempt_slot} if day else None,
    }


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
    writeback.finished_at, writeback.error_code = clock.now(), ""
    writeback.save(update_fields=["status", "confirmed_by", "finished_at", "error_code"])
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
    seconds = min(1800, 20 * 2 ** min(writeback.attempts // 3, 7))  # soon at first, then back off
    writeback.next_try_at = clock.now() + timedelta(seconds=seconds)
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
    shipment.opted_out = shipment.opted_out or bool(state.get("opted_out"))  # never back to False
    shipment.address = state.get("address") or shipment.address
    if "timeline" in state:
        shipment.tms_timeline = state["timeline"]
    shipment.save(update_fields=[  # only what the TMS told us: ingest may be updating the other columns
        "tms_status", "payment_mode", "payment_link", "next_attempt_date", "next_attempt_slot", "opted_out",
        "address", "tms_timeline",
    ])
