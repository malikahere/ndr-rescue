"""JSON endpoints: the eval hooks, the TMS webhook and the health check."""
import json
import os
import logging
from datetime import timedelta
from functools import wraps

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import DatabaseError
from django.http import Http404, JsonResponse
from django.utils.crypto import constant_time_compare
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .. import clock, crypto
from ..agent import llm
from ..models import Conversation, Lease, LlmCall, Shipment, Tenant, WriteBack
from ..services import ingest, lease, nudge, orchestrator, worker
from ..tms import TmsClient, TmsError, TmsUnavailable

log = logging.getLogger(__name__)


def error(status, message):
    return JsonResponse({"error": message}, status=status)


def json_body(request):
    try:
        body = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) else None


def eval_hook(view):
    """POST only, JSON only, and invisible unless EVAL_HOOKS_ENABLED is set."""

    @csrf_exempt
    @require_POST
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not settings.EVAL_HOOKS_ENABLED:
            raise Http404
        body = json_body(request)
        if body is None:
            return error(400, "Body must be a JSON object.")
        return view(request, body, *args, **kwargs)

    return wrapped


@eval_hook
def eval_start(request, body):
    awb, api_key = orchestrator.clean(body.get("awb") or ""), orchestrator.clean(body.get("tms_api_key") or "")
    if not awb or not api_key or not (awb + api_key).isascii():
        return error(400, "awb and tms_api_key are required.")
    tenant = Tenant.for_key(api_key)
    client = TmsClient(tenant)
    try:
        row = client.ndr(awb)
    except TmsError as exc:
        if exc.status == 401 and not tenant.shipment_set.exists():
            tenant.delete()
        return error(401 if exc.status == 401 else 502, f"TMS said: {exc.code}")
    except TmsUnavailable:
        return error(503, "The TMS did not answer. Please retry.")
    if not row:
        return error(404, "No NDR for this AWB.")
    shipment, _ = ingest.upsert(tenant, row)
    # Many conversations on one key share 30 calls a minute. When it gets tight, skip the second read for
    # a shipment the feed has just shown as open; a write to an opted-out customer is still refused.
    tight = row.get("status") == "open" and client.limiter.used() > 10
    try:
        conversation = orchestrator.start(shipment, "eval", trust_mirror=tight)
    except lease.Busy:
        return error(409, "This shipment is busy. Please retry.")
    last = conversation.messages.exclude(author="customer").last()
    silent = conversation.status == Conversation.OPTED_OUT or not last
    return JsonResponse({"conversation_id": str(conversation.pk), "messages": [] if silent else [{"text": last.text}]})


@eval_hook
def eval_message(request, body, conversation_id):
    text = orchestrator.clean(body.get("text") or "")
    if not text:
        return error(400, "text is required.")
    if not _exists(conversation_id):
        return error(404, "No such conversation.")
    try:
        replies = orchestrator.receive(conversation_id, text)
    except lease.Busy as exc:
        return error(409, str(exc))
    return JsonResponse({"messages": [{"text": reply} for reply in replies]})


def _exists(conversation_id):
    try:
        return Conversation.objects.filter(pk=conversation_id).exists()
    except (ValidationError, ValueError):
        return False


def webhook_token():
    """The TMS does not sign webhooks, so the URL itself is the secret."""
    return crypto.fingerprint("tms-webhook")[:32]


@csrf_exempt
@require_POST
def tms_webhook(request, token):
    """ndr.created. The body is not trusted or even read: it only makes the worker poll now instead of in
    a few minutes. The feed is polled anyway, because the webhook is known to drop events."""
    if not constant_time_compare(token, webhook_token()):
        raise Http404
    Lease.objects.filter(name="poll").update(until=None)
    nudge.wake_worker()
    return JsonResponse({"ok": True})


@require_GET
def ping(request):
    """For uptime monitors. Does not touch the database, so the database may sleep."""
    return JsonResponse({"ok": True})


@require_GET
def health(request):
    """200 with "problems" when something needs a look, 503 when we cannot work at all."""
    try:
        return JsonResponse(_health())
    except DatabaseError:
        log.exception("health check: the database does not answer")
        return JsonResponse({"ok": False, "problems": ["the database does not answer"]}, status=503)


def _health():
    lease = Lease.objects.filter(name="worker").first()
    last_llm = LlmCall.objects.exclude(model__startswith="whisper").order_by("-id").first()
    worker_alive = bool(lease and lease.until and lease.until > clock.now())
    stuck = WriteBack.objects.filter(status=WriteBack.PENDING, created_at__lt=clock.now() - timedelta(hours=1)).count()
    problems = [] if worker_alive else ["the background worker is not running"]
    if stuck:
        problems.append(f"{stuck} TMS updates have waited more than an hour")
    return {
        "version": os.environ.get("RENDER_GIT_COMMIT", "local")[:7], "ok": True, "problems": problems,
        "worker_alive": worker_alive,
        "shipments": Shipment.objects.count(),
        "writes_pending": WriteBack.objects.filter(status=WriteBack.PENDING).count(),
        "eval_hooks": settings.EVAL_HOOKS_ENABLED,
        "llm": {
            "enabled": llm.available(), "model": llm.model() if llm.available() else None,
            "last_error": last_llm.error if last_llm else "",
        },
    }
