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
from . import demo, ingest, lease, orchestrator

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
    """One round of work. Each job is isolated: a TMS outage must not stop the reminders, so the jobs
    that do not need the TMS run first and a TMS job gives up at the first sign of an outage."""
    if not Lease.take("worker", holder, seconds=900):
        return False
    jobs = [remind_silent, hand_over_silent, finish_parked_writes, poll_feed, open_conversations, simulate_customers, prune]
    for job in jobs:
        try:
            job()
        except (TmsUnavailable, TmsError) as exc:
            log.warning("%s: TMS problem: %s", job.__name__, exc)
        except lease.Busy:
            pass  # someone is in that conversation right now; next round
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
    for shipment in uncontacted(tenant).order_by("-attempted_at")[: settings.MAX_NEW_CONVERSATIONS_PER_TICK]:
        orchestrator.start(shipment, "live", background=True)


def uncontacted(tenant):
    """Failures nobody has been contacted about since they happened. A second failure counts again."""
    oldest = clock.now() - timedelta(hours=settings.MAX_FAILURE_AGE_HOURS)  # older parcels are already going back
    talked = Conversation.objects.filter(shipment=OuterRef("pk"), started_at__gte=OuterRef("attempted_at"))
    waiting = Shipment.objects.filter(tenant=tenant, tms_status="NDR", opted_out=False, attempted_at__gt=oldest)
    return waiting.filter(~Exists(talked))


def simulate_customers():
    tenant = pilot_tenant() if settings.SEED_DEMO else None
    if tenant:
        for _ in range(3):
            if not demo.play_next(tenant):
                break


def _waiting_since(minutes, reminded):
    """Open conversations where nothing was said for a while. The orchestrator re-checks each one."""
    cutoff = clock.now() - timedelta(minutes=minutes)
    return Conversation.objects.filter(
        status=Conversation.ACTIVE, assigned_to=None, needs_human=False,
        reminder_sent_at__isnull=not reminded, last_outbound_at__lt=cutoff,
    ).order_by("last_outbound_at").values_list("pk", flat=True)[:200]


def remind_silent():
    if in_contact_hours():
        _each(orchestrator.remind, _waiting_since(settings.REMINDER_AFTER_MINUTES, reminded=False))


def hand_over_silent():
    _each(orchestrator.give_up_waiting, _waiting_since(settings.HANDOFF_AFTER_MINUTES, reminded=True))


def _each(action, conversation_ids):
    for pk in list(conversation_ids):
        try:
            action(pk)
        except lease.Busy:
            continue


def finish_parked_writes():
    """Stops at the first shipment that still cannot be settled: the TMS is probably down."""
    due = WriteBack.objects.filter(status=WriteBack.PENDING, next_try_at__lte=clock.now()).order_by("id")
    for shipment in Shipment.objects.filter(pk__in=due.values("shipment_id"))[:20]:
        try:
            if not orchestrator.finish_parked(shipment):
                return
        except lease.Busy:
            continue


def prune():
    TmsCall.objects.filter(created_at__lt=clock.now() - timedelta(days=2)).delete()


def expire_silence(conversation):
    """Demo helper: act as if the reminder and hand-over timers had run out for one conversation."""
    if orchestrator.remind(conversation.pk):
        return "The one reminder was sent."
    if orchestrator.give_up_waiting(conversation.pk):
        return "Still no reply, so the desk has it now."
    return "Nothing to wait for: the customer spoke last, or this chat is finished."
