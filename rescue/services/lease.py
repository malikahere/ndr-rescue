"""One thing at a time per shipment.

Two quick taps on "yes", a retried request, the worker and the desk all take this lease first. It is a
lease and not a database transaction because we call the TMS while holding it; it expires if we crash.
"""
import time
import uuid
from contextlib import contextmanager
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from ..models import Shipment
from ..tms import time_limit

LEASE_SECONDS = 120
WORK_SECONDS = 80  # all TMS calls made under one lease, so the lease always outlives the work


class Busy(Exception):
    """Someone else is working on this shipment."""


@contextmanager
def hold(shipment_id, wait=30):
    token, give_up = uuid.uuid4().hex, time.monotonic() + wait
    while True:
        now = timezone.now()
        free = Q(locked_until__isnull=True) | Q(locked_until__lt=now)
        taken = Shipment.objects.filter(free, pk=shipment_id).update(
            locked_until=now + timedelta(seconds=LEASE_SECONDS), lock_token=token
        )
        if taken:
            break
        if time.monotonic() >= give_up:
            raise Busy("This conversation is still handling another message.")
        time.sleep(0.1)
    try:
        with time_limit(WORK_SECONDS):
            yield
    finally:  # release only our own lease
        Shipment.objects.filter(pk=shipment_id, lock_token=token).update(locked_until=None)
