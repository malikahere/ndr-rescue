"""The customer side: a WhatsApp-style web chat, the try-it demo and the browser voice call.
A conversation's random UUID is the customer's access link, like the link in a real message."""
from django.contrib import messages
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.timezone import localtime
from django.views.decorators.http import require_GET, require_POST

from ..agent.speech import PHRASES, VOICE, voice_for
from ..models import LANGUAGES, REASONS, Conversation
from ..services import ingest, lease, orchestrator, voice, worker
from ..tms import TmsClient, TmsError, TmsUnavailable


@require_GET
def home(request):
    return render(request, "rescue/home.html", {"reasons": REASONS, "languages": LANGUAGES})


@require_POST
def demo_start(request):
    """Create a fresh NDR in our sandbox tenant and open its chat."""
    reason, language = request.POST.get("reason"), request.POST.get("language")
    if reason not in dict(REASONS) or language not in dict(LANGUAGES):
        raise Http404
    name = (request.POST.get("name") or "Asha").strip()[:30]
    try:
        tenant = worker.pilot_tenant()
        row = TmsClient(tenant).create_ndr(reason, language, name)
        shipment, _ = ingest.upsert(tenant, row)
        conversation = orchestrator.start(shipment, "demo", trust_mirror=True)
    except (TmsError, TmsUnavailable, AttributeError, lease.Busy):
        messages.error(request, "The TMS sandbox did not answer. Please try again in a few seconds.")
        return redirect("home")
    return redirect("chat", conversation.pk)


def chat(request, conversation_id):
    conversation = get_object_or_404(Conversation.objects.select_related("shipment"), pk=conversation_id)
    return render(request, "rescue/chat.html", {"c": conversation, "s": conversation.shipment})


def call(request, conversation_id):
    """Bonus: a voice call in the browser. Speech runs on the device; the brain is the same agent."""
    conversation = get_object_or_404(Conversation.objects.select_related("shipment"), pk=conversation_id)
    return render(request, "rescue/call.html", {
        "c": conversation, "s": conversation.shipment, "voice": VOICE[conversation.language],
        "phrases": PHRASES, "stt": voice.available(),
    })


@require_POST
def call_turn(request, conversation_id):
    """One spoken turn: audio in, the agent's answer out, in a single round trip to keep the pause short."""
    conversation = get_object_or_404(Conversation.objects.select_related("shipment"), pk=conversation_id)
    audio = request.FILES.get("audio")
    if not audio or audio.size > voice.MAX_BYTES:
        return JsonResponse({"error": "audio"}, status=400)
    try:
        text = voice.transcribe(audio.read(), audio.size / 32000, conversation)  # 16 kHz, 16 bit, mono
    except voice.Unavailable:
        return JsonResponse({"error": "speech"}, status=503)
    ours = conversation.messages.exclude(author="customer").last()
    over_us = request.POST.get("over") == "1"  # they spoke while we did
    unheard = request.POST.get("unheard") == "1"  # and before our question was out
    dropped = ""
    if not text:
        dropped = "noise"
    elif over_us and ours and voice.is_echo(text, ours.speech or ours.text):
        dropped = "echo"
    elif unheard and (voice.is_listening_noise(text) or orchestrator.would_confirm(conversation, text)):
        dropped = "go on"
    if dropped:
        return JsonResponse({"dropped": dropped})
    try:
        orchestrator.receive(conversation.pk, text, by_voice=True)
    except lease.Busy:
        return JsonResponse({"error": "busy"}, status=409)
    conversation.refresh_from_db()
    return JsonResponse({"heard": text, **_news(conversation, request)})


def chat_messages(request, conversation_id):
    """GET: messages after ?after=<id>, plus the live side panel. POST: the customer says something."""
    conversation = get_object_or_404(Conversation.objects.select_related("shipment"), pk=conversation_id)
    if request.method == "POST":
        text = (request.POST.get("text") or "").strip()
        if text:
            try:
                orchestrator.receive(conversation.pk, text, by_voice=request.POST.get("by_voice") == "1")
            except lease.Busy:
                return JsonResponse({"error": "busy"}, status=409)
        conversation.refresh_from_db()
    return JsonResponse(_news(conversation, request))


def _news(conversation, request):
    """Everything the chat and the call show after message ?after=<id>."""
    after = request.GET.get("after", "0")
    rows = conversation.messages.filter(pk__gt=int(after) if after.isdigit() else 0)
    return {
        "messages": [
            {
                "id": m.pk, "author": m.author, "text": m.text, "time": f"{localtime(m.created_at):%H:%M}",
                "speech": m.speech or m.text, "voice": voice_for(m.speech or m.text),
            }
            for m in rows
        ],
        "voice": VOICE[conversation.language],
        "status": conversation.get_status_display(),
        "options": orchestrator.day_options(conversation),
        "panel": panel(conversation) if conversation.source == "demo" else None,
    }


def panel(conversation):
    """What the desk and the TMS see. Shown to the tester only in demo chats."""
    s = conversation.shipment
    s.refresh_from_db()
    plan = f"{s.next_attempt_date:%a %d %b}, {s.next_attempt_slot}" if s.next_attempt_date else "none"
    return {
        "tms": [
            ["Status", s.tms_status], ["Next attempt", plan], ["Payment", s.payment_mode],
            ["Address", ", ".join(filter(None, [s.address.get("line1"), s.address.get("landmark"), s.address.get("pincode")]))],
            ["Opted out", "yes" if s.opted_out else "no"],
        ],
        "events": [
            {"time": f"{localtime(e.created_at):%H:%M:%S}", "kind": e.label, "detail": e.detail}
            for e in s.events.all()
        ],
    }


@require_POST
def demo_skip_time(request, conversation_id):
    """Demo only: pretend the silence timer ran out (reminder first, then the desk)."""
    conversation = get_object_or_404(Conversation, pk=conversation_id, source="demo")
    try:
        return JsonResponse({"result": worker.expire_silence(conversation)})
    except lease.Busy:
        return JsonResponse({"result": "The chat is busy. Try again in a second."})
