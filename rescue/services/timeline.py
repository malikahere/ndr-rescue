"""Append one line to a shipment's timeline."""
from ..agent.masking import mask
from ..models import Event


def record(shipment, kind, detail="", conversation=None, actor="agent"):
    return Event.objects.create(
        shipment=shipment, conversation=conversation, kind=kind, detail=mask(detail)[:300], actor=actor
    )
