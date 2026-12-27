"""The NDR desk's console: live list, conversation view, takeover, metrics, brand settings, LLM audit."""
import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_GET, require_POST

from .. import crypto
from ..agent import address, schedule
from ..models import ACTIONS, LANGUAGES, REASONS, BrandConfig, Conversation, LlmCall, Shipment, WriteBack
from ..services import lease, metrics, orchestrator, queue, risk

TMS_ERRORS = {
    "SUNDAY": "there is no delivery on Sundays", "BAD_DATE": "the day must be within the next 3 days",
    "BAD_SLOT": "that slot does not exist", "NOT_SERVICEABLE": "we do not deliver to that pincode",
    "BAD_PINCODE": "that pincode does not exist", "OPTED_OUT": "the customer has opted out",
    "NOT_SAVED": "the TMS said yes but does not show the change, please check it there",
}

FILTERS = {  # query parameter -> (label, choices, model field)
    "status": ("Status", Conversation.STATUSES, "status"),
    "reason": ("Reason", REASONS, "shipment__reason_code"),
    "outcome": ("Outcome", Conversation.OUTCOMES, "outcome"),
    "language": ("Language", LANGUAGES, "language"),
    "source": ("Source", Conversation.SOURCES, "source"),
}


def filtered(request, params=None):
    """Apply the list filters from the query string."""
    params = request.GET if params is None else params
    rows = Conversation.objects.select_related("shipment", "assigned_to")
    for name, (_, choices, field) in FILTERS.items():
        value = params.get(name)
        if value in dict(choices):
            rows = rows.filter(**{field: value})
    if params.get("brand"):
        rows = rows.filter(shipment__brand=params["brand"])
    if params.get("desk"):
        rows = rows.filter(needs_human=True)
    if params.get("nobody_came"):
        rows = rows.filter(no_attempt_claimed=True)
    if params.get("risk"):
        rows = risk.for_conversations(rows).filter(risk__gte=risk.HIGH)
    search = (params.get("q") or "").strip()
    if search:
        rows = rows.filter(Q(shipment__awb__icontains=search) | Q(shipment__customer_name__icontains=search))
    return rows


def _numbers(request, rows):
    """The tiles: one source at a time, and which one."""
    source = metrics.source_in(request.GET)
    return {"m": metrics.summary(rows.filter(source=source)), "source": source, "source_label": dict(Conversation.SOURCES)[source]}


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
    rows = filtered(request)
    page = Paginator(queue.ordered(rows), 25).get_page(request.GET.get("page"))
    for c in page:
        c.risk_level = risk.level(c.risk)
    query = request.GET.copy()
    query.pop("page", None), query.pop("partial", None)
    context = {"page": page, "query": query.urlencode(), "queue": queue.size(rows), **_numbers(request, rows)}
    if request.GET.get("partial"):
        return render(request, "rescue/_list.html", context)
    context.update(menus=_filter_menus(request), q=request.GET.get("q", ""), desk=request.GET.get("desk"), risk=request.GET.get("risk"), nobody_came=request.GET.get("nobody_came"))
    return render(request, "rescue/list.html", context)


@login_required
@require_GET
def conversation_detail(request, conversation_id):
    c = get_object_or_404(Conversation.objects.select_related("shipment", "assigned_to"), pk=conversation_id)
    context = {
        "c": c, "s": c.shipment, "risk": risk.explain(c.shipment_id), "thread": c.messages.all(), "events": c.shipment.events.all(),
        "writes": c.shipment.writebacks.all(), "mine": c.assigned_to_id == request.user.id,
        "days": schedule.open_days(), "slots": schedule.SLOTS,
        "others": c.shipment.conversations.exclude(pk=c.pk),
        "tms_events": [{**e, "at": parse_datetime(e.get("at") or "")} for e in c.shipment.tms_timeline],
    }
    if not request.GET.get("partial"):  # what they typed before the TMS or we said no
        typed = request.session.pop(f"typed-{c.pk}", None)
        typed = json.loads(crypto.decrypt(typed)) if typed else {}
        context["typed"] = typed
        context["form"] = {k: typed.get(k, c.shipment.address.get(k, "")) for k in ("line1", "landmark", "pincode")}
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
    except (PermissionError, lease.Busy, ValueError) as exc:
        messages.error(request, str(exc))
        _remember_input(request, conversation_id)
    return redirect("conversation", conversation_id)


def _remember_input(request, conversation_id):
    keep = ("action", "text", "date", "slot", "line1", "landmark", "pincode")
    typed = {k: request.POST[k][:500] for k in keep if k in request.POST}
    request.session[f"typed-{conversation_id}"] = crypto.encrypt(json.dumps(typed))  # an address, so not in plain text


def _desk_write(request, conversation_id, action):
    post = request.POST
    if action == "reattempt":
        day, slot = post.get("date", ""), post.get("slot", "")
        try:
            bookable = slot in schedule.SLOTS and not schedule.problem_with(schedule.as_date(day), slot)
        except ValueError:
            bookable = False
        if not bookable:
            raise ValueError("Pick a day in the next 3 days (no Sundays) and a slot that has not passed.")
        payload = {"date": day, "slot": slot, "note": f"Booked by desk ({request.user.username})"}
    elif action == "address":
        payload = {k: post.get(k, "").strip()[:200] for k in ("line1", "landmark", "pincode")}
        if not payload["line1"] or not payload["pincode"]:
            raise ValueError("House and street, and the pincode, are needed.")
        current = Conversation.objects.select_related("shipment").get(pk=conversation_id).shipment.address.get("city", "")
        payload["city"] = address.city_for(payload["pincode"], current)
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
        messages.error(request, f"Not saved: {TMS_ERRORS.get(row.error_code, 'the TMS said ' + row.error_code)}.")
        _remember_input(request, conversation_id)


@login_required
@require_GET
def metrics_page(request):
    rows, shipments = filtered(request), Shipment.objects.all()
    if request.GET.get("brand"):
        shipments = shipments.filter(brand=request.GET["brand"])
    if request.GET.get("reason"):
        shipments = shipments.filter(reason_code=request.GET["reason"])
    numbers = _numbers(request, rows)
    tracked = shipments.filter(pk__in=metrics.shipments_of(numbers["source"]).values("pk"))
    if any(request.GET.get(name) for name in ("status", "outcome", "language")):  # these describe a chat
        tracked = tracked.filter(pk__in=rows.values("shipment_id"))
    one_source = rows.filter(source=numbers["source"])
    every_source = request.GET.copy()
    every_source.pop("source", None)
    menus = _filter_menus(request)
    for menu in menus:
        if menu["name"] == "source":  # never a mix, so there is no "All" here
            menu.update(value=numbers["source"], required=True)
    return render(request, "rescue/metrics.html", {
        **numbers, "kpi": metrics.kpis(tracked, one_source, numbers["m"]), "at_risk": risk.most_at_risk(tracked), "on_time": metrics.reached_on_time(shipments), "by_source": metrics.breakdown(filtered(request, every_source), "source"), "menus": menus,
        "by_reason": metrics.breakdown(one_source, "shipment__reason_code"), "by_brand": metrics.breakdown(one_source, "shipment__brand"),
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
@require_GET
def llm_audit(request):
    if not request.user.is_staff:
        messages.error(request, "Only a lead can open the LLM audit.")
        return redirect("console")
    page = Paginator(LlmCall.objects.order_by("-id"), 30).get_page(request.GET.get("page"))
    return render(request, "rescue/llm.html", {"page": page})
