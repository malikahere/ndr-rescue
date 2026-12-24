"""TMS client: retries, backoff, rate limiting, pagination.

What the sandbox taught us (the docs do not say):
- 5xx and timeouts are ambiguous on writes: the write may have happened. Never retry one without its key.
- An Idempotency-Key is remembered per tenant, NOT per shipment, and replays the first result even if
  the payload changed. So a key must name the shipment and the payload (writeback.py builds it).
- per_page is capped at 50 whatever you ask for.
"""
import logging
import random
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta

import requests
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import Tenant, TmsCall

log = logging.getLogger(__name__)


class TmsError(Exception):
    """The TMS answered with a definite no (4xx). Retrying will not help."""

    def __init__(self, status, code, message=""):
        super().__init__(f"{status} {code} {message}".strip())
        self.status, self.code, self.message = status, code, message


class TmsUnavailable(Exception):
    """No definite answer: 5xx, timeout, dropped connection, or no rate budget before the deadline."""


_time_limit = ContextVar("tms_time_limit", default=None)


@contextmanager
def time_limit(seconds):
    """All TMS calls inside this block together get `seconds`. Keeps one web request, which may need
    several calls and waits, inside the caller's timeout and inside our lease on the shipment."""
    token = _time_limit.set(time.monotonic() + seconds)
    try:
        yield
    finally:
        _time_limit.reset(token)


class RateLimiter:
    """Sliding 60 s window kept in the database, so the web process and the worker share one budget."""

    KEPT_FOR_WRITES = 4  # reads leave a few calls free: a customer's "yes" matters more than another lookup

    def __init__(self, tenant, background=False):
        self.tenant = tenant
        self.rate = settings.TMS_BACKGROUND_RATE if background else settings.TMS_RATE_PER_MINUTE

    def used(self):
        since = timezone.now() - timedelta(seconds=60)
        return TmsCall.objects.filter(tenant=self.tenant, created_at__gt=since).count()

    def acquire(self, method, path, deadline):
        while True:
            call, wait = self._try(method, path)
            if call:
                return call
            if time.monotonic() + wait > deadline:
                raise TmsUnavailable("rate budget exhausted")
            time.sleep(wait)

    @transaction.atomic
    def _try(self, method, path):
        Tenant.objects.select_for_update().get(pk=self.tenant.pk)  # one counter at a time
        now = timezone.now()
        window = TmsCall.objects.filter(tenant=self.tenant, created_at__gt=now - timedelta(seconds=60))
        limit = self.rate if method == "POST" else self.rate - self.KEPT_FOR_WRITES
        if window.count() < limit:
            return TmsCall.objects.create(tenant=self.tenant, method=method, path=path[:120], created_at=now), 0
        # The window frees up when the limit-th newest call turns 60 seconds old.
        blocking = window.order_by("-created_at")[limit - 1]
        return None, max(0.05, 60.05 - (now - blocking.created_at).total_seconds())


class TmsClient:
    CONNECT_TIMEOUT, READ_TIMEOUT = 4, 10
    BACKOFF = [0.3, 0.8, 1.6, 3, 5]

    def __init__(self, tenant, background=False):
        self.tenant = tenant
        self.limiter = RateLimiter(tenant, background)
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Bearer {tenant.api_key}"
        self.budget = 70  # seconds one operation may take, retries and one full rate window included

    # --- plumbing ---

    def once(self, method, path, deadline, key=None, **kwargs):
        """One HTTP request. Returns the response for 2xx, raises TmsError or TmsUnavailable otherwise.
        429 is handled here because it is never ambiguous: a rate-limited request did nothing."""
        headers = {"Idempotency-Key": key} if key else {}
        while True:
            call = self.limiter.acquire(method, path, deadline)
            started = time.monotonic()
            timeout = (self.CONNECT_TIMEOUT, max(1, min(self.READ_TIMEOUT, deadline - started)))
            try:
                response = self.session.request(
                    method, settings.TMS_BASE_URL + path, headers=headers, timeout=timeout, **kwargs
                )
            except requests.RequestException as exc:
                self._log(call, 0, started)
                raise TmsUnavailable(type(exc).__name__) from exc
            self._log(call, response.status_code, started)
            if response.status_code != 429:
                break
            wait = _retry_after(response)
            if time.monotonic() + wait > deadline:
                raise TmsUnavailable("rate limited")
            time.sleep(wait)
        if response.status_code >= 500:
            raise TmsUnavailable(f"HTTP {response.status_code}")
        try:
            body = response.json()
        except ValueError as exc:  # a truncated or non-JSON body is a lost response, not a success
            raise TmsUnavailable("unreadable response") from exc
        if response.status_code >= 400:
            error = body.get("error") or {}
            raise TmsError(response.status_code, error.get("code", "UNKNOWN"), error.get("message", ""))
        response.data = body
        return response

    def _log(self, call, status, started):
        ms = int((time.monotonic() - started) * 1000)
        TmsCall.objects.filter(pk=call.pk).update(status=status, ms=ms)
        log.info("tms %s %s -> %s in %sms", call.method, call.path, status or "no response", ms)

    def pause(self, attempt, deadline):
        """Exponential backoff with jitter. Returns False when there is no time left for another try."""
        delay = self.BACKOFF[min(attempt, len(self.BACKOFF) - 1)] * random.uniform(0.7, 1.3)
        if time.monotonic() + delay > deadline:
            return False
        time.sleep(delay)
        return True

    def deadline(self):
        own = time.monotonic() + self.budget
        return min(own, _time_limit.get() or own)

    def get(self, path, **params):
        """Reads are safe to repeat, so just retry until the budget runs out."""
        deadline, attempt = self.deadline(), 0
        while True:
            try:
                return self.once("GET", path, deadline, params=params or None).data
            except TmsUnavailable:
                if not self.pause(attempt, deadline):
                    raise
                attempt += 1

    # --- reads ---

    def ndr_page(self, page=1, status="open"):
        return self.get("/v1/ndr", status=status, page=page, per_page=50)

    def ndr_pages(self, status="open"):
        """Walk every page. next_page is null on the last one."""
        page = 1
        while page:
            body = self.ndr_page(page, status)
            yield body["data"]
            page = body.get("next_page")

    def ndr(self, awb):
        rows = self.get("/v1/ndr", awb=awb)["data"]
        return rows[0] if rows else None

    def shipment(self, awb):
        return self.get(f"/v1/shipments/{awb}")

    def pincode(self, pincode):
        return self.get(f"/v1/pincodes/{pincode}")

    # --- sandbox helpers ---

    def create_ndr(self, reason_code, language, customer_name):
        deadline = self.deadline()
        payload = {"reason_code": reason_code, "language": language, "customer_name": customer_name}
        for attempt in range(4):
            try:
                return self.once("POST", "/v1/sandbox/ndr", deadline, json=payload).data
            except TmsUnavailable:  # worst case: an extra unused test shipment
                if not self.pause(attempt, deadline):
                    raise
        raise TmsUnavailable("could not create a test NDR")

    def register_webhook(self, url):
        return self.once("POST", "/v1/webhooks", self.deadline(), json={"url": url}).data


def _retry_after(response):
    try:
        return min(60.0, max(0.5, float(response.headers.get("Retry-After", 2))))
    except ValueError:
        return 2.0


def create_sandbox_tenant(name):
    response = requests.post(f"{settings.TMS_BASE_URL}/v1/sandbox/tenants", json={"name": name}, timeout=20)
    response.raise_for_status()
    return response.json()["api_key"]
