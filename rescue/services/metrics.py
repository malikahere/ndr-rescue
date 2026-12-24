"""Numbers for the console and for Ritu's Friday question: how many did we rescue, at what cost?"""
from datetime import timedelta
from statistics import median

from django.conf import settings
from django.db.models import Count, F, Q, Sum

from ..models import REASONS, Conversation, LlmCall, Message, WriteBack

# A rescue is a delivery saved so far: the customer confirmed a way forward and the TMS has it.
# The sandbox never reports "delivered", so the true rescue rate needs the TMS's final status.
RESCUED = ["reattempt", "address", "prepaid"]


def summary(conversations):
    """`conversations` is any filtered queryset; opted-out customers we never wrote to are left out."""
    contacted = conversations.filter(messages__author="agent").distinct()
    total = contacted.count()
    replied = contacted.filter(last_inbound_at__isnull=False).count()
    resolved = contacted.filter(resolved_at__isnull=False).count()
    rescued = contacted.filter(outcome__in=RESCUED).count()
    minutes = [
        (end - start).total_seconds() / 60
        for start, end in contacted.filter(resolved_at__isnull=False).values_list("started_at", "resolved_at")
    ]
    on_time = _reached_on_time(contacted)
    cost = _cost(contacted)
    writes = WriteBack.objects.filter(conversation__in=contacted)
    return {
        "contacted": total,
        "replied": replied,
        "resolved": resolved,
        "rescued": rescued,
        "rescued_pct": _pct(rescued, total),
        "resolved_pct": _pct(resolved, total),
        "replied_pct": _pct(replied, total),
        "returned": contacted.filter(outcome="rto").count(),
        "opted_out": contacted.filter(status=Conversation.OPTED_OUT).count(),
        "needs_human": contacted.filter(needs_human=True).count(),
        "no_attempt": contacted.filter(no_attempt_claimed=True).count(),
        "median_minutes": round(median(minutes), 1) if minutes else None,
        "on_time": on_time,
        "cost": cost,
        "cost_per_rescue": round(cost["total"] / rescued, 2) if rescued else None,
        "writes": writes.count(),
        "writes_done": writes.filter(status=WriteBack.DONE).count(),
        "writes_pending": writes.filter(status=WriteBack.PENDING).count(),
        "duplicates_avoided": writes.filter(confirmed_by__in=["replay", "readback"]).count(),
    }


def _pct(part, whole):
    return round(100 * part / whole, 1) if whole else 0


def _reached_on_time(contacted):
    """Share contacted within 30 minutes. Only failures that happened after the pilot went live count:
    nobody can reach last Sunday's failure within 30 minutes."""
    fresh = contacted.filter(source="live", shipment__attempted_at__gte=F("shipment__tenant__created_at"))
    count = fresh.count()
    quick = fresh.filter(started_at__lte=F("shipment__attempted_at") + timedelta(minutes=30)).count()
    return {"count": count, "pct": _pct(quick, count) if count else None}


def _cost(contacted):
    messages = Message.objects.filter(conversation__in=contacted).exclude(author="customer").count()
    llm = LlmCall.objects.filter(conversation__in=contacted).aggregate(calls=Count("id"), inr=Sum("cost_inr"))
    whatsapp = round(messages * settings.WHATSAPP_INR_PER_MESSAGE, 2)
    llm_inr = round(float(llm["inr"] or 0), 2)
    return {"messages": messages, "whatsapp": whatsapp, "llm_calls": llm["calls"], "llm": llm_inr, "total": round(whatsapp + llm_inr, 2)}


def breakdown(conversations, field):
    """Rescue rate per reason or brand."""
    rows = (
        conversations.values(value=F(field))
        .annotate(
            contacted=Count("id"),
            rescued=Count("id", filter=Q(outcome__in=RESCUED)),
            returned=Count("id", filter=Q(outcome="rto")),
            desk=Count("id", filter=Q(needs_human=True)),
        )
        .order_by("-contacted")
    )
    labels = dict(REASONS)
    return [{**row, "label": labels.get(row["value"], row["value"]), "pct": _pct(row["rescued"], row["contacted"])} for row in rows]
