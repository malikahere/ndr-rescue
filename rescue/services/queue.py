"""Who the desk should answer first.

Two kinds of chats need a person: a customer who is waiting for an answer, and one who never replied.
The first kind comes first, longest wait on top. Nothing is stored: the wait is read from the timeline.
"""
from django.db.models import Case, DateTimeField, F, IntegerField, OuterRef, Q, Subquery, Value, When

from ..models import Conversation, Event, Message
from . import risk

SILENT = "no reply after one reminder"
NO_SLOT = "done, but no delivery slot chosen"
NEVER_ANSWERED = Q(assigned_to__isnull=True) & (Q(handoff_reason=SILENT) | Q(handoff_reason__endswith=NO_SLOT))
WAITING = Q(needs_human=True) & ~NEVER_ANSWERED


def customer_waits(conversation):
    """The same rule for one conversation in memory."""
    silent = conversation.handoff_reason == SILENT or conversation.handoff_reason.endswith(NO_SLOT)
    return conversation.needs_human and (bool(conversation.assigned_to_id) or not silent)


def ordered(conversations):
    """Waiting customers (longest first), then silent ones (highest risk first), then the rest, newest first."""
    handed = Event.objects.filter(conversation=OuterRef("pk"), kind="HANDED_TO_DESK").order_by("-id").values("created_at")[:1]
    # With a person in the chat, the wait starts at the first message that person has not answered.
    unanswered = Message.objects.filter(conversation=OuterRef("pk"), author="customer", created_at__gt=OuterRef("last_outbound_at"))
    unanswered = unanswered.order_by("id").values("created_at")[:1]
    return risk.for_conversations(conversations).annotate(
        rank=Case(When(WAITING, then=Value(0)), When(needs_human=True, then=Value(1)), default=Value(2), output_field=IntegerField()),
        waiting_since=Case(
            When(WAITING & Q(assigned_to__isnull=False), then=Subquery(unanswered)),
            When(WAITING, then=Subquery(handed)),
            default=None, output_field=DateTimeField(),
        ),
    ).order_by("rank", F("waiting_since").asc(nulls_last=True), Case(When(rank=1, then=F("risk")), default=None).desc(nulls_last=True), "-started_at")


def size(conversations):
    return {
        "total": conversations.filter(needs_human=True).count(),
        "waiting": conversations.filter(WAITING).count(),
    }
