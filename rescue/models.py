"""Data model. See ARCHITECTURE.md for the diagram and the reasons."""
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.db.models import Q

from . import clock, crypto

REASONS = [
    ("CUSTOMER_NOT_REACHABLE", "Not reachable"),
    ("ADDRESS_ISSUE", "Address issue"),
    ("COD_NOT_READY", "Cash not ready"),
    ("CUSTOMER_REFUSED", "Refused"),
    ("FUTURE_DELIVERY_REQUESTED", "Asked for later"),
]
LANGUAGES = [("en", "English"), ("hinglish", "Hinglish"), ("hi", "Hindi"), ("ta", "Tamil")]
ACTIONS = [
    ("reattempt", "Schedule re-attempt"),
    ("address", "Correct address"),
    ("prepaid", "Switch to prepaid"),
    ("rto", "Confirm return"),
]


class Tenant(models.Model):
    """One TMS account (API key). The pilot has one; each eval run brings its own."""

    name = models.CharField(max_length=80)
    kind = models.CharField(max_length=10, default="pilot", choices=[("pilot", "Pilot"), ("eval", "Eval")])
    key_hash = models.CharField(max_length=64, unique=True)
    key_encrypted = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    @classmethod
    def for_key(cls, api_key, kind="eval", name="Eval run"):
        tenant, _ = cls.objects.get_or_create(
            key_hash=crypto.fingerprint(api_key),
            defaults={"kind": kind, "name": name, "key_encrypted": crypto.encrypt(api_key)},
        )
        return tenant

    @property
    def api_key(self):
        return crypto.decrypt(self.key_encrypted)


class BrandConfig(models.Model):
    """What the agent may do and how it sounds, per brand (G2)."""

    TONES = [("friendly", "Friendly"), ("formal", "Formal")]
    name = models.CharField(max_length=80, unique=True)
    tone = models.CharField(max_length=10, choices=TONES, default="friendly")
    allowed_actions = models.JSONField(default=list)
    languages = models.JSONField(default=list)
    support_contact = models.CharField(max_length=80, blank=True)

    @classmethod
    def for_brand(cls, name):
        config, _ = cls.objects.get_or_create(
            name=name or "Unknown",
            defaults={"allowed_actions": [a for a, _ in ACTIONS], "languages": [l for l, _ in LANGUAGES]},
        )
        return config

    @classmethod
    def for_shipment(cls, shipment):
        """The eval hooks always run on the default rules: the demo logins are public, and a visitor
        who switches an action off must not change what an evaluation sees."""
        if shipment.tenant.kind == "eval":
            return cls(name=shipment.brand, allowed_actions=[a for a, _ in ACTIONS], languages=[l for l, _ in LANGUAGES])
        return cls.for_brand(shipment.brand)


class Shipment(models.Model):
    """Our copy of one failed shipment. The TMS stays the source of truth."""

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
    awb = models.CharField(max_length=40)
    ndr_id = models.CharField(max_length=40)
    brand = models.CharField(max_length=80)
    reason_code = models.CharField(max_length=40)
    courier_remark = models.CharField(max_length=200, blank=True)
    attempt_no = models.PositiveSmallIntegerField(default=1)
    attempted_at = models.DateTimeField()
    payment_mode = models.CharField(max_length=20, default="COD")
    cod_amount = models.PositiveIntegerField(default=0)
    item = models.CharField(max_length=120, blank=True)
    customer_name = models.CharField(max_length=120, blank=True)
    phone_encrypted = models.TextField(blank=True)
    phone_hash = models.CharField(max_length=64, blank=True, db_index=True)
    preferred_language = models.CharField(max_length=10, blank=True)
    address = models.JSONField(default=dict)
    # mirror of the last state the TMS told us
    tms_status = models.CharField(max_length=30, default="NDR")
    next_attempt_date = models.DateField(null=True, blank=True)
    next_attempt_slot = models.CharField(max_length=10, blank=True)
    payment_link = models.URLField(blank=True)
    opted_out = models.BooleanField(default=False)
    tms_timeline = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)
    # lease: one message or job at a time per shipment (see services/lease.py)
    locked_until = models.DateTimeField(null=True, blank=True)
    lock_token = models.CharField(max_length=32, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant", "awb"], name="one_row_per_awb")]
        indexes = [models.Index(fields=["tenant", "-attempted_at"])]

    @property
    def phone_masked(self):
        phone = crypto.decrypt(self.phone_encrypted)
        return f"******{phone[-4:]}" if phone else "-"

    @property
    def reason_label(self):
        return dict(REASONS).get(self.reason_code, self.reason_code)

    @property
    def first_name(self):
        return self.customer_name.split(" ")[0] if self.customer_name else ""


class Conversation(models.Model):
    ACTIVE, HUMAN, RESOLVED, CLOSED, OPTED_OUT = "active", "human", "resolved", "closed", "opted_out"
    STATUSES = [
        (ACTIVE, "Agent talking"),
        (HUMAN, "With the desk"),
        (RESOLVED, "Resolved"),
        (CLOSED, "Closed politely"),
        (OPTED_OUT, "Opted out"),
    ]
    SOURCES = [("live", "Live feed"), ("demo", "Try-it demo"), ("simulated", "Simulated customer"), ("eval", "Eval hook")]
    OUTCOMES = ACTIONS + [("opt_out", "Opted out")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    shipment = models.ForeignKey(Shipment, on_delete=models.CASCADE, related_name="conversations")
    source = models.CharField(max_length=10, choices=SOURCES, default="live")
    language = models.CharField(max_length=10, choices=LANGUAGES, default="en")
    status = models.CharField(max_length=10, choices=STATUSES, default=ACTIVE, db_index=True)
    outcome = models.CharField(max_length=10, choices=OUTCOMES, blank=True)
    draft = models.JSONField(default=dict)  # what the agent has collected so far
    # human takeover
    needs_human = models.BooleanField(default=False, db_index=True)
    handoff_reason = models.CharField(max_length=120, blank=True)
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    no_attempt_claimed = models.BooleanField(default=False)  # customer says the courier never came
    # clock
    started_at = models.DateTimeField(default=clock.now, db_index=True)
    last_outbound_at = models.DateTimeField(null=True, blank=True)
    last_inbound_at = models.DateTimeField(null=True, blank=True)
    reminder_sent_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    failed_again = models.BooleanField(default=False)  # the re-attempt we booked failed too

    class Meta:
        ordering = ["-started_at"]


class Message(models.Model):
    AUTHORS = [("customer", "Customer"), ("agent", "Agent"), ("desk", "NDR desk")]
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    author = models.CharField(max_length=10, choices=AUTHORS)
    text = models.TextField()
    speech = models.TextField(blank=True, default="")  # what a voice call says instead of `text`
    created_at = models.DateTimeField(default=clock.now)

    class Meta:
        ordering = ["id"]


class Event(models.Model):
    """Per-shipment timeline: everything we did or learned, in order."""

    shipment = models.ForeignKey(Shipment, on_delete=models.CASCADE, related_name="events")
    conversation = models.ForeignKey(Conversation, null=True, on_delete=models.CASCADE, related_name="events")
    kind = models.CharField(max_length=40)
    detail = models.CharField(max_length=300, blank=True)
    actor = models.CharField(max_length=60, default="agent")
    created_at = models.DateTimeField(default=clock.now)

    class Meta:
        ordering = ["id"]

    LABELS = {
        "NDR_RECEIVED": "Failure received", "CONTACTED": "Customer contacted", "NOT_CONTACTED": "Not contacted",
        "MESSAGE_SENT": "Message sent", "MESSAGE_RECEIVED": "Customer replied", "CUSTOMER_CONFIRMED": "Customer said yes",
        "REATTEMPT_SCHEDULED": "Re-attempt booked", "ADDRESS_UPDATED": "Address corrected", "PREPAID_LINK_CREATED": "Payment link created",
        "RTO_CONFIRMED": "Return confirmed", "OPTED_OUT": "Opted out", "TMS_REJECTED": "TMS said no", "TMS_WRITE_PENDING": "TMS not answering",
        "DUPLICATE_SKIPPED": "Repeat not sent", "NO_ATTEMPT_CLAIMED": "Says nobody came", "HANDED_TO_DESK": "Handed to the desk",
        "ASKED_AGAIN": "Asked for the desk again",
        "TAKEN_OVER": "Desk took over", "RELEASED": "Handed back to the agent", "PROMISE_BLOCKED": "Desk message blocked",
    }

    @property
    def label(self):
        return self.LABELS.get(self.kind, self.kind.replace("_", " ").capitalize())


class WriteBack(models.Model):
    """Outbox row for one TMS write. Saved BEFORE the call, so a crash or a lost response is
    retried with the same Idempotency-Key and can never become a second booking."""

    PENDING, DONE, FAILED, SUPERSEDED = "pending", "done", "failed", "superseded"
    shipment = models.ForeignKey(Shipment, on_delete=models.CASCADE, related_name="writebacks")
    conversation = models.ForeignKey(Conversation, null=True, on_delete=models.CASCADE, related_name="writebacks")
    action = models.CharField(max_length=20)
    payload = models.JSONField(default=dict)
    idempotency_key = models.CharField(max_length=120, unique=True)
    batch = models.CharField(max_length=32, blank=True)  # writes agreed in one "yes": if one fails, the later ones stop
    status = models.CharField(max_length=10, default=PENDING, db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    # how we know it landed: response / replay (TMS deduped a retry) / readback (we re-read the shipment) /
    # already (the TMS showed it before we wrote)
    confirmed_by = models.CharField(max_length=10, blank=True)
    error_code = models.CharField(max_length=40, blank=True)
    requested_by = models.CharField(max_length=60, default="agent")
    next_try_at = models.DateTimeField(default=clock.now)
    created_at = models.DateTimeField(default=clock.now)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["id"]


class OptOut(models.Model):
    """Permanent do-not-message list, keyed by a hash so the list itself holds no phone numbers."""

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
    customer_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=clock.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant", "customer_hash"], name="one_opt_out")]


class TmsCall(models.Model):
    """Every TMS request. Doubles as the rate limiter's sliding window, shared by all processes."""

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
    method = models.CharField(max_length=6)
    path = models.CharField(max_length=120)
    status = models.PositiveSmallIntegerField(default=0)  # 0 = no response
    ms = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(db_index=True)


class LlmCall(models.Model):
    """Audit log of what left our servers. The prompt is stored exactly as sent, i.e. masked."""

    conversation = models.ForeignKey(Conversation, null=True, on_delete=models.CASCADE, related_name="llm_calls")
    model = models.CharField(max_length=60)
    prompt = models.TextField()
    response = models.TextField(blank=True)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    cost_inr = models.DecimalField(max_digits=10, decimal_places=5, default=0)
    error = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(default=clock.now)


class Pincode(models.Model):
    """Cache of the TMS serviceability endpoint (saves rate limit; refreshed daily)."""

    pincode = models.CharField(max_length=6, unique=True)
    serviceable = models.BooleanField()
    checked_at = models.DateTimeField(default=clock.now)


class Lease(models.Model):
    """Named lock with an expiry, so only one worker runs at a time and a dead one is replaced."""

    name = models.CharField(max_length=40, unique=True)
    holder = models.CharField(max_length=40, blank=True)
    until = models.DateTimeField(null=True)

    @classmethod
    def take(cls, name, holder, seconds):
        cls.objects.get_or_create(name=name)
        now = clock.now()
        return bool(
            cls.objects.filter(name=name)
            .filter(Q(holder=holder) | Q(until__isnull=True) | Q(until__lt=now))
            .update(holder=holder, until=now + timedelta(seconds=seconds))
        )
