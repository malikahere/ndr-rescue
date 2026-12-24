"""The do-not-message list."""
from .. import crypto
from ..models import OptOut, Shipment


def _customer_hash(shipment, source):
    """Real customers are identified by phone, so STOP covers every shipment they have with us.
    The sandbox gives every hand-made test NDR the same phone number, so for eval and demo traffic
    the shipment itself is the customer; otherwise one tester's STOP would silence all the others."""
    if source in ("eval", "demo") or not shipment.phone_hash:
        return crypto.fingerprint(f"awb:{shipment.awb}")
    return shipment.phone_hash


def is_opted_out(shipment, source):
    return (
        shipment.opted_out
        or OptOut.objects.filter(
            tenant=shipment.tenant, customer_hash=_customer_hash(shipment, source)
        ).exists()
    )


def add(shipment, source):
    OptOut.objects.get_or_create(tenant=shipment.tenant, customer_hash=_customer_hash(shipment, source))
    type(shipment).objects.filter(pk=shipment.pk).update(opted_out=True)
    shipment.opted_out = True


def other_shipments(shipment, source):
    """The same customer's other parcels in this tenant that the TMS does not know about yet."""
    if source in ("eval", "demo") or not shipment.phone_hash:
        return []
    others = Shipment.objects.filter(tenant=shipment.tenant, phone_hash=shipment.phone_hash, opted_out=False)
    found = list(others.exclude(pk=shipment.pk))
    others.update(opted_out=True)
    return found
