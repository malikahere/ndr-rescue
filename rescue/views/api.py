"""JSON endpoints: the eval hooks, the TMS webhook and the health check."""
import json
import logging
from functools import wraps

from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import Http404, JsonResponse
from django.utils.crypto import constant_time_compare
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .. import clock, crypto
from ..agent import llm
from ..models import Conversation, Lease, LlmCall, Shipment, Tenant, WriteBack
from ..services import ingest, nudge, orchestrator, worker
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
    awb, api_key = str(body.get("awb") or "").strip(), str(body.get("tms_api_key") or "").strip()
    if not awb or not api_key:
        return error(400, "awb and tms_api_key are required.")
    tenant = Tenant.for_key(api_key)
    try:
        row = TmsClient(tenant).ndr(awb)
    except TmsError as exc:
        if exc.status == 401 and not tenant.shipment_set.exists():
            tenant.delete()
        return error(401 if exc.status == 401 else 502, f"TMS said: {exc.code}")
    except TmsUnavailable:
        return error(503, "The TMS did not answer. Please retry.")
    if not row:
        return error(404, "No NDR for this AWB.")
    shipment, _ = ingest.upsert(tenant, row)
    conversation = orchestrator.start(shipment, "eval")
    fresh = conversation.status == Conversation.ACTIVE and not conversation.last_inbound_at
    messages = [{"text": m.text} for m in conversation.messages.exclude(author="customer")] if fresh else []
    return JsonResponse({"conversation_id": str(conversation.pk), "messages": messages})


@eval_hook
def eval_message(request, body, conversation_id):
    text = str(body.get("text") or "").strip()
    if not text:
        return error(400, "text is required.")
    if not _exists(conversation_id):
        return error(404, "No such conversation.")
    try:
        replies = orchestrator.receive(conversation_id, text)
    except TimeoutError:
        return error(409, "This conversation is still handling another message.")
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
    """ndr.created. The body is only a hint: we read the event back from the TMS before trusting it.
    The feed is polled as well, because the webhook is known to drop events."""
    if not constant_time_compare(token, webhook_token()):
        raise Http404
    body, tenant = json_body(request) or {}, worker.pilot_tenant()
    event = body.get("data") or body.get("ndr") or body
    awb = event.get("awb") if isinstance(event, dict) else None
    if tenant and isinstance(awb, str):
        try:
            row = TmsClient(tenant, background=True).ndr(awb)
            if row:
                ingest.upsert(tenant, row)
        except (TmsError, TmsUnavailable):
            log.warning("webhook: could not read back an event; the next poll will find it")
    Lease.objects.filter(name="poll").update(until=None)  # poll on the next tick
    nudge.wake_worker()
    return JsonResponse({"ok": True})


@require_GET
def ping(request):
    """For uptime monitors. Does not touch the database, so the database may sleep."""
    return JsonResponse({"ok": True})


@require_GET
def health(request):
    lease = Lease.objects.filter(name="worker").first()
    last_llm = LlmCall.objects.order_by("-id").first()
    return JsonResponse({
        "ok": True,
        "worker_alive": bool(lease and lease.until and lease.until > clock.now()),
        "shipments": Shipment.objects.count(),
        "writes_pending": WriteBack.objects.filter(status=WriteBack.PENDING).count(),
        "eval_hooks": settings.EVAL_HOOKS_ENABLED,
        "llm": {
            "enabled": llm.available(), "model": settings.LLM_MODEL if llm.available() else None,
            "last_error": last_llm.error if last_llm else "",
        },
    })
