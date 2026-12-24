"""Background jobs: poll the TMS, open conversations, send the one reminder, hand silent customers to
the desk, and finish writes that were parked while the TMS was down.

Runs as `manage.py run_worker` next to the web process. A database lease keeps it to one at a time.
"""
import logging
from datetime import timedelta

from django.conf import settings
from django.db.models import Exists, OuterRef

from .. import clock
from ..models import Conversation, Lease, Message, Shipment, Tenant, TmsCall, WriteBack
from ..tms import TmsClient, TmsError, TmsUnavailable, create_sandbox_tenant
from . import demo, ingest, orchestrator, timeline

log = logging.getLogger(__name__)


def pilot_tenant():
    """The tenant whose NDR feed we serve. Without a configured key, make a sandbox tenant once."""
    if settings.TMS_API_KEY:
        return Tenant.for_key(settings.TMS_API_KEY, kind="pilot", name="Pilot")
    tenant = Tenant.objects.filter(kind="pilot").first()
    if not tenant and settings.TMS_AUTO_TENANT:
        tenant = Tenant.for_key(create_sandbox_tenant("ndr-rescue-pilot"), kind="pilot", name="Pilot (sandbox)")
    return tenant


def in_contact_hours():
    start, end = settings.CONTACT_HOURS
    return start <= clock.ist_now().hour < end


def tick(holder):
    """One round of work. Each job is isolated: a TMS outage must not stop the reminders."""
    if not Lease.take("worker", holder, seconds=600):
        return False
    jobs = [finish_parked_writes, remind_silent, hand_over_silent, poll_feed, open_conversations, simulate_customers, prune]
    for job in jobs:
        try:
            job()
        except (TmsUnavailable, TmsError) as exc:
            log.warning("%s: TMS problem: %s", job.__name__, exc)
        except Exception:
            log.exception("%s failed", job.__name__)
    return True


def has_work_soon():
    """Is anything happening that deserves another look in seconds rather than minutes?"""
    recent = clock.now() - timedelta(minutes=5)
    return (
        WriteBack.objects.filter(status=WriteBack.PENDING).exists()
        or Message.objects.filter(created_at__gt=recent).exists()
        or Lease.objects.filter(name="poll", until=None).exists()
    )


def poll_feed():
    tenant = pilot_tenant()
    if not tenant or not Lease.take("poll", clock.now().isoformat(), settings.POLL_SECONDS):
        return
    empty = not Shipment.objects.filter(tenant=tenant).exists()
    full = Lease.take("full-poll", clock.now().isoformat(), 3600) or empty
    new = ingest.poll(TmsClient(tenant, background=True), full)
    if new:
        log.info("poll: %s new NDR events", len(new))


def open_conversations():
    """Contact the freshest failures first: they are the ones still inside the 30-minute promise."""
    tenant = pilot_tenant()
    if not tenant or not in_contact_hours():
        return
    talked = Conversation.objects.filter(shipment=OuterRef("pk"))
    oldest = clock.now() - timedelta(hours=settings.MAX_FAILURE_AGE_HOURS)  # older parcels are already going back
    waiting = Shipment.objects.filter(
        tenant=tenant, tms_status="NDR", opted_out=False, attempted_at__gt=oldest
    ).filter(~Exists(talked))
    for shipment in waiting.order_by("-attempted_at")[: settings.MAX_NEW_CONVERSATIONS_PER_TICK]:
        orchestrator.start(shipment, "live", background=True)


def simulate_customers():
    tenant = pilot_tenant() if settings.SEED_DEMO else None
    if tenant:
        for _ in range(3):
            if not demo.play_next(tenant):
                break


def _silent(minutes, reminded):
    cutoff = clock.now() - timedelta(minutes=minutes)
    waiting = Conversation.objects.filter(
        status=Conversation.ACTIVE, assigned_to=None, needs_human=False,
        reminder_sent_at__isnull=not reminded, last_outbound_at__lt=cutoff,
    )
    # silent = we spoke last
    return [c for c in waiting[:200] if not c.last_inbound_at or c.last_inbound_at <= c.last_outbound_at]


def remind_silent():
    if in_contact_hours():
        for conversation in _silent(settings.REMINDER_AFTER_MINUTES, reminded=False):
            orchestrator.remind(conversation.pk)


def hand_over_silent():
    for conversation in _silent(settings.HANDOFF_AFTER_MINUTES, reminded=True):
        orchestrator.hand_to_desk(conversation, "no reply after one reminder")


def finish_parked_writes():
    due = WriteBack.objects.filter(status=WriteBack.PENDING, next_try_at__lte=clock.now(),
                                   created_at__lt=clock.now() - timedelta(minutes=2))
    for row in due.select_related("shipment__tenant")[:20]:
        orchestrator.finish_pending(row)


def prune():
    TmsCall.objects.filter(created_at__lt=clock.now() - timedelta(days=2)).delete()


def expire_silence(conversation):
    """Demo helper: act as if the reminder and hand-over timers had run out for one conversation."""
    if not conversation.reminder_sent_at:
        orchestrator.remind(conversation.pk)
        return "reminded"
    if conversation.status == Conversation.ACTIVE:
        orchestrator.hand_to_desk(conversation, "no reply after one reminder")
        return "handed over"
    timeline.record(conversation.shipment, "NO_CHANGE", "nothing left to expire", conversation, "system")
    return "nothing to do"
