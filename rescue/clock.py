"""One place to ask what time it is, so tests and the eval harness can freeze it."""
from contextlib import contextmanager
from contextvars import ContextVar

from django.utils import timezone

_frozen = ContextVar("frozen_now", default=None)


def now():
    return _frozen.get() or timezone.now()


def ist_now():
    return timezone.localtime(now())


def ist_today():
    return ist_now().date()


@contextmanager
def freeze(moment):
    token = _frozen.set(moment)
    try:
        yield
    finally:
        _frozen.reset(token)
