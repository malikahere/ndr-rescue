"""Plays scripted sample customers against the real sandbox, so the console has something to show.
These conversations are labelled "Simulated customer" everywhere and can be filtered out."""
import json

from django.conf import settings
from django.db.models import Exists, OuterRef

from ..models import Conversation, Shipment
from . import orchestrator

SCRIPTS = settings.BASE_DIR / "eval" / "data" / "sample_conversations.jsonl"


def play_next(tenant):
    """Play one more script. Returns False when the quota is used up."""
    done = Conversation.objects.filter(source="simulated").count()
    if done >= settings.SEED_DEMO_CONVERSATIONS:
        return False
    with open(SCRIPTS, encoding="utf-8") as handle:
        script = json.loads(handle.readlines()[done])
    talked = Conversation.objects.filter(shipment=OuterRef("pk"))
    shipment = (
        Shipment.objects.filter(tenant=tenant, reason_code=script["reason_code"], tms_status="NDR", opted_out=False)
        .filter(~Exists(talked)).order_by("attempted_at").first()
    )
    if not shipment:
        return False
    shipment.preferred_language = script["language"]
    shipment.save(update_fields=["preferred_language"])
    conversation = orchestrator.start(shipment, "simulated", background=True)
    for turn in script["customer_turns"]:
        orchestrator.receive(conversation.pk, turn)
    return True
