"""The NDR desk's console: live list, conversation view, takeover, metrics, brand settings, LLM audit."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from ..agent import schedule
from ..models import ACTIONS, LANGUAGES, REASONS, BrandConfig, Conversation, LlmCall, WriteBack
from ..services import metrics, orchestrator
from .api import webhook_token

lead_only = user_passes_test(lambda user: user.is_staff)

FILTERS = {  # query parameter -> (label, choices, model field)
    "status": ("Status", Conversation.STATUSES, "status"),
    "reason": ("Reason", REASONS, "shipment__reason_code"),
    "outcome": ("Outcome", Conversation.OUTCOMES, "outcome"),
    "language": ("Language", LANGUAGES, "language"),
    "source": ("Source", Conversation.SOURCES, "source"),
}


def filtered(request):
    """Apply the list filters from the query string."""
    rows = Conversation.objects.select_related("shipment", "assigned_to")
    for name, (_, choices, field) in FILTERS.items():
        value = request.GET.get(name)
        if value in dict(choices):
            rows = rows.filter(**{field: value})
    if request.GET.get("brand"):
        rows = rows.filter(shipment__brand=request.GET["brand"])
    if request.GET.get("desk"):
        rows = rows.filter(needs_human=True)
    search = (request.GET.get("q") or "").strip()
    if search:
        rows = rows.filter(Q(shipment__awb__icontains=search) | Q(shipment__customer_name__icontains=search))
    return rows


def _filter_menus(request):
    menus = [
        {"name": name, "label": label, "choices": choices, "value": request.GET.get(name, "")}
        for name, (label, choices, _) in FILTERS.items()
    ]
    brands = [(b, b) for b in BrandConfig.objects.order_by("name").values_list("name", flat=True)]
    return menus + [{"name": "brand", "label": "Brand", "choices": brands, "value": request.GET.get("brand", "")}]


@login_required
@require_GET
def conversation_list(request):
    """?partial=1 returns only the table, which the page re-fetches every few seconds."""
    rows = filtered(request).order_by("-needs_human", "-started_at")
    page = Paginator(rows, 25).get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None), query.pop("partial", None)
    context = {"page": page, "query": query.urlencode()}
    if request.GET.get("partial"):
        return render(request, "rescue/_list.html", context)
    context.update(menus=_filter_menus(request), m=metrics.summary(filtered(request)), q=request.GET.get("q", ""), desk=request.GET.get("desk"))
    return render(request, "rescue/list.html", context)


@login_required
@require_GET
def conversation_detail(request, conversation_id):
    c = get_object_or_404(Conversation.objects.select_related("shipment", "assigned_to"), pk=conversation_id)
    context = {
        "c": c, "s": c.shipment, "thread": c.messages.all(), "events": c.shipment.events.all(),
        "writes": c.shipment.writebacks.all(), "mine": c.assigned_to_id == request.user.id,
        "days": schedule.open_days(), "slots": schedule.SLOTS,
        "others": c.shipment.conversations.exclude(pk=c.pk),
    }
    template = "rescue/_detail.html" if request.GET.get("partial") else "rescue/detail.html"
    return render(request, template, context)


@login_required
@require_POST
def conversation_action(request, conversation_id):
    """Every button on the conversation page posts here with an `action`."""
    get_object_or_404(Conversation, pk=conversation_id)
    action, post = request.POST.get("action"), request.POST
    try:
        if action == "take":
            orchestrator.take_over(conversation_id, request.user)
        elif action == "release":
            orchestrator.release(conversation_id, request.user)
        elif action == "say" and post.get("text", "").strip():
            orchestrator.desk_message(conversation_id, request.user, post["text"].strip())
        elif action in ("reattempt", "address", "prepaid", "rto"):
            _desk_write(request, conversation_id, action)
    except (PermissionError, TimeoutError, ValueError) as exc:
        messages.error(request, str(exc))
    return redirect("conversation", conversation_id)


def _desk_write(request, conversation_id, action):
    post = request.POST
    if action == "reattempt":
        day, slot = post.get("date", ""), post.get("slot", "")
        if slot not in schedule.SLOTS or schedule.problem_with(schedule.as_date(day), slot):
            raise ValueError("Pick a day in the next 3 days (no Sundays) and a slot that has not passed.")
        payload = {"date": day, "slot": slot, "note": f"Booked by desk ({request.user.username})"}
    elif action == "address":
        payload = {k: post.get(k, "").strip() for k in ("line1", "landmark", "city", "pincode")}
        if not all(payload.values()):
            raise ValueError("House and street, landmark, city and pincode are all needed.")
    elif action == "prepaid":
        payload = {"mode": "prepaid"}
    else:
        payload = {"reason": f"Return confirmed by desk ({request.user.username})"}
    row = orchestrator.desk_write(conversation_id, request.user, action, payload)
    if row.status == WriteBack.DONE:
        messages.success(request, "Saved in the TMS.")
    elif row.status == WriteBack.PENDING:
        messages.warning(request, "The TMS is not answering. It will be retried automatically, do not submit it again.")
    else:
        messages.error(request, f"The TMS rejected this: {row.error_code}")


@login_required
@require_GET
def metrics_page(request):
    rows = filtered(request)
    return render(request, "rescue/metrics.html", {
        "m": metrics.summary(rows), "menus": _filter_menus(request),
        "by_reason": metrics.breakdown(rows, "shipment__reason_code"), "by_brand": metrics.breakdown(rows, "shipment__brand"),
    })


@login_required
def brands(request):
    if request.method == "POST":
        if not request.user.is_staff:
            messages.error(request, "Only a lead can change brand settings.")
            return redirect("brands")
        config = get_object_or_404(BrandConfig, pk=request.POST.get("id"))
        config.tone = request.POST.get("tone") if request.POST.get("tone") in dict(BrandConfig.TONES) else config.tone
        config.allowed_actions = [a for a, _ in ACTIONS if a in request.POST.getlist("actions")]
        config.languages = [l for l, _ in LANGUAGES if l in request.POST.getlist("languages")] or ["en"]
        config.support_contact = request.POST.get("support_contact", "").strip()[:80]
        config.save()
        messages.success(request, f"{config.name} saved. It applies from the next message.")
        return redirect("brands")
    return render(request, "rescue/brands.html", {
        "brands": BrandConfig.objects.order_by("name"), "actions": ACTIONS, "languages": LANGUAGES, "tones": BrandConfig.TONES,
    })


@login_required
@lead_only
@require_GET
def llm_audit(request):
    page = Paginator(LlmCall.objects.order_by("-id"), 30).get_page(request.GET.get("page"))
    return render(request, "rescue/llm.html", {"page": page, "webhook_token": webhook_token()})
