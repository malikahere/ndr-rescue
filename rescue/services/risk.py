"""How likely is it that this parcel fails again or goes back? A score from 0 to 100, and why.

These are rules, not a trained model: the TMS never reports "delivered", so there is nothing to learn from
yet. The points are our judgement. After a pilot, replace them with what really happened (see README).

Each factor is written once, as a database condition. The same list sorts 2,000 shipments, filters the
console and explains one score, so the number and its reasons cannot disagree.
"""
from django.db.models import Case, Exists, F, IntegerField, OuterRef, Q, Subquery, Value, When
from django.db.models.functions import Greatest, Least

from ..models import Conversation, Shipment, WriteBack

HIGH, MEDIUM = 60, 35


def _factors():
    since = {"shipment": OuterRef("pk")}
    silent = Conversation.objects.filter(**since, started_at__gte=OuterRef("attempted_at"), reminder_sent_at__isnull=False, last_inbound_at__isnull=True)
    fixed = WriteBack.objects.filter(**since, action="address", status=WriteBack.DONE, finished_at__gte=OuterRef("attempted_at"))
    return [  # (reason shown to the desk, points, condition)
        ("Customer refused the parcel", 45, Q(reason_code="CUSTOMER_REFUSED")),
        ("Says it was not ordered", 10, Q(courier_remark__icontains="not ordered")),
        ("Address was wrong or incomplete", 30, Q(reason_code="ADDRESS_ISSUE")),
        ("Customer could not be reached", 25, Q(reason_code="CUSTOMER_NOT_REACHABLE")),
        ("Cash was not ready", 20, Q(reason_code="COD_NOT_READY")),
        ("Asked for a later day", 10, Q(reason_code="FUTURE_DELIVERY_REQUESTED")),
        ("Failed twice", 15, Q(attempt_no=2)),
        ("Failed three times or more", 25, Q(attempt_no__gte=3)),
        ("₹1,500 or more to pay in cash", 10, Q(payment_mode="COD", cod_amount__gte=1500)),
        ("No answer to our message and reminder", 15, Exists(silent)),
        ("Opted out, so we cannot write", 15, Q(opted_out=True)),
        ("New delivery booked", -30, Q(tms_status="REATTEMPT_SCHEDULED")),
        ("Address corrected", -20, Exists(fixed)),
        ("Will pay online", -10, Q(payment_mode__startswith="PREPAID")),
    ]


def scored(shipments):
    """Adds `risk` to each shipment. A parcel that is already going back has none."""
    factors = _factors()
    points = {f"risk_{i}": Case(When(rule, then=Value(n)), default=Value(0), output_field=IntegerField()) for i, (_, n, rule) in enumerate(factors)}
    total = sum((F(name) for name in points), Value(0))
    return shipments.annotate(**points).annotate(risk=Case(
        When(tms_status__startswith="RTO", then=None),
        default=Greatest(Value(0), Least(Value(100), total)), output_field=IntegerField(),
    ))


def for_conversations(conversations):
    shipment = scored(Shipment.objects.filter(pk=OuterRef("shipment_id")))
    return conversations.annotate(risk=Subquery(shipment.values("risk")[:1], output_field=IntegerField()))


def level(score):
    return "" if score is None else "high" if score >= HIGH else "medium" if score >= MEDIUM else "low"


def reasons(shipment):
    """[(reason, points)] for a shipment that came out of scored(), biggest first."""
    found = [(text, points) for i, (text, points, _) in enumerate(_factors()) if getattr(shipment, f"risk_{i}")]
    return sorted(found, key=lambda pair: -pair[1])


def explain(pk):
    """One shipment with its score, level and reasons."""
    return _describe(scored(Shipment.objects.filter(pk=pk)).get())


def most_at_risk(shipments, limit=10):
    """The desk's worklist: parcels we can still save, highest risk first, then the freshest failure."""
    rows = scored(shipments).filter(risk__gte=MEDIUM).order_by("-risk", "-attempted_at")
    latest = Conversation.objects.filter(shipment=OuterRef("pk")).order_by("-started_at").values("pk")[:1]
    return [_describe(s) for s in rows.annotate(chat=Subquery(latest))[:limit]]


def _describe(shipment):
    shipment.risk_level, shipment.risk_reasons = level(shipment.risk), reasons(shipment)
    return shipment
