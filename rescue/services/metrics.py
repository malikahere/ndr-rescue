"""Numbers for the console and for Ritu's Friday question: how many did we rescue, at what cost?

The unit is a shipment, not a chat: only the latest conversation of each shipment counts. Rescued means a
re-attempt is booked in the TMS and has not failed again. A corrected address or a payment link without a
delivery slot is progress, not a rescue, and is shown on its own. The sandbox never reports "delivered",
so the true delivery rate has to come from the TMS later.

Only the live feed counts unless a source is picked. Demo, sample and test chats always answer, so mixing
them in would turn our own typing into a rescue rate.
"""
from datetime import timedelta
from statistics import median

from django.conf import settings
from django.db.models import Count, Exists, F, OuterRef, Q, Subquery, Sum
from django.utils.timezone import localtime

from .. import clock
from ..models import REASONS, Conversation, LlmCall, Message, Shipment, WriteBack

SAVED = ["reattempt", "address", "prepaid"]
RESCUED = Q(outcome__in=SAVED, resolved_at__isnull=False, failed_again=False)
HALF_WAY = Q(outcome__in=["address", "prepaid"], resolved_at__isnull=True)
ON_TIME = timedelta(minutes=30)
MEDIAN_NEEDS = 5  # resolved chats; with fewer, the median is only one or two customers' own waiting time


def latest_contacted(conversations):
    """Customers we really wrote to, one row per shipment."""
    wrote = Message.objects.filter(conversation=OuterRef("pk"), author="agent")
    newer = Conversation.objects.filter(shipment=OuterRef("shipment"), started_at__gt=OuterRef("started_at"))
    return conversations.filter(Exists(wrote)).filter(~Exists(newer))


def source_in(params):
    """The one source these numbers are about."""
    return params.get("source") if params.get("source") in dict(Conversation.SOURCES) else "live"


def summary(conversations):
    """`conversations` is any filtered queryset."""
    contacted = latest_contacted(conversations)
    n = contacted.aggregate(
        contacted=Count("id"),
        replied=Count("id", filter=Q(last_inbound_at__isnull=False)),
        resolved=Count("id", filter=Q(resolved_at__isnull=False)),
        rescued=Count("id", filter=RESCUED),
        half_way=Count("id", filter=HALF_WAY),
        returned=Count("id", filter=Q(outcome="rto")),
        opted_out=Count("id", filter=Q(status=Conversation.OPTED_OUT)),
        needs_human=Count("id", filter=Q(needs_human=True)),
        no_attempt=Count("id", filter=Q(no_attempt_claimed=True)),
        failed_again=Count("id", filter=Q(shipment__attempt_no__gt=1)),
    )
    minutes = [
        (end - start).total_seconds() / 60
        for start, end in contacted.filter(resolved_at__isnull=False).values_list("started_at", "resolved_at")
    ]
    cost = _cost(conversations)
    writes = WriteBack.objects.filter(conversation__in=conversations)
    return {
        **n,
        "rescued_pct": _pct(n["rescued"], n["contacted"]),
        "resolved_pct": _pct(n["resolved"], n["contacted"]),
        "replied_pct": _pct(n["replied"], n["contacted"]),
        "median_minutes": round(median(minutes), 1) if len(minutes) >= MEDIAN_NEEDS else None,
        "median_needs": MEDIAN_NEEDS,
        "cost": cost,
        "cost_per_rescue": round(cost["total"] / n["rescued"], 2) if n["rescued"] else None,
        **writes.aggregate(
            writes=Count("id"),
            writes_done=Count("id", filter=Q(status=WriteBack.DONE)),
            writes_pending=Count("id", filter=Q(status=WriteBack.PENDING)),
            lost_responses=Count("id", filter=Q(confirmed_by__in=["replay", "readback"])),
        ),
    }


def shipments_of(source):
    """The parcels behind one source. Live includes those nobody has been contacted about yet."""
    if source == "live":
        return Shipment.objects.filter(tenant__kind="pilot").exclude(conversations__source__in=["demo", "simulated"])
    return Shipment.objects.filter(Exists(Conversation.objects.filter(shipment=OuterRef("pk"), source=source)))


def kpis(shipments, conversations, numbers):
    """The headline figures. Everything we track has failed at least once: the TMS only sends us failures.
    "Delivered" is never reported, so a re-attempt counts as successful once its day has passed and no new
    failure came in. `numbers` is summary(conversations)."""
    n = shipments.aggregate(
        shipments=Count("id"), failures=Sum("attempt_no", default=0),
        returned=Count("id", filter=Q(tms_status__startswith="RTO")),
    )
    booked = latest_contacted(conversations).filter(RESCUED)
    low, high = settings.RTO_COST_INR
    return {
        **n,
        "recovered": numbers["rescued"],
        "successful": booked.filter(shipment__next_attempt_date__lt=clock.ist_today()).count(),
        "rto_pct": _pct(n["returned"], n["shipments"]),
        "saved_low": numbers["rescued"] * low, "saved_high": numbers["rescued"] * high,
        "rto_low": low, "rto_high": high,
    }


def reached_on_time(shipments):
    """Share of failures contacted within 30 minutes. Failures nobody has contacted count against us.
    The clock runs in contact hours only: a failure at 11 pm is due at 8:30 the next morning.
    Only failures since the pilot went live count: nobody can reach last Sunday's failure in time."""
    fresh = shipments.filter(tenant__kind="pilot", attempted_at__gte=F("tenant__created_at"))
    fresh = fresh.exclude(conversations__source__in=["demo", "simulated"])
    first = Conversation.objects.filter(shipment=OuterRef("pk"), started_at__gte=OuterRef("attempted_at"))
    first = Subquery(first.order_by("started_at").values("started_at")[:1])
    rows = [(_due(failed), contacted) for failed, contacted in fresh.distinct().annotate(first=first).values_list("attempted_at", "first")]
    now = clock.now()
    judged = [contacted is not None and contacted <= due for due, contacted in rows if contacted or due <= now]
    return {"count": len(judged), "pct": _pct(sum(judged), len(judged)) if judged else None}


def _due(failed_at):
    opens, closes = settings.CONTACT_HOURS
    start = localtime(failed_at)
    if start.hour >= closes:
        start = (start + timedelta(days=1)).replace(hour=opens, minute=0, second=0, microsecond=0)
    elif start.hour < opens:
        start = start.replace(hour=opens, minute=0, second=0, microsecond=0)
    return start + ON_TIME


def _pct(part, whole):
    return round(100 * part / whole, 1) if whole else 0


def _cost(conversations):
    """Messages and LLM only. The desk's time is not in here."""
    messages = Message.objects.filter(conversation__in=conversations).exclude(author="customer").count()
    llm = LlmCall.objects.exclude(model__startswith="whisper").filter(conversation__in=conversations).aggregate(calls=Count("id"), inr=Sum("cost_inr"))
    whatsapp = round(messages * settings.WHATSAPP_INR_PER_MESSAGE, 2)
    llm_inr = round(float(llm["inr"] or 0), 2)
    return {"messages": messages, "whatsapp": whatsapp, "llm_calls": llm["calls"], "llm": llm_inr, "total": round(whatsapp + llm_inr, 2)}


def breakdown(conversations, field):
    """The same numbers per reason, brand or source."""
    rows = (
        latest_contacted(conversations).values(value=F(field))
        .annotate(
            contacted=Count("id"),
            rescued=Count("id", filter=RESCUED),
            half_way=Count("id", filter=HALF_WAY),
            returned=Count("id", filter=Q(outcome="rto")),
            desk=Count("id", filter=Q(needs_human=True)),
        )
        .order_by("-contacted")
    )
    labels = {**dict(REASONS), **dict(Conversation.SOURCES)}
    return [{**row, "label": labels.get(row["value"], row["value"]), "pct": _pct(row["rescued"], row["contacted"])} for row in rows]
