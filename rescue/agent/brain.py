"""The conversation policy: given what we know and one new message, decide what to do.

Pure logic. It never touches the database, the TMS or the network (callables are passed in), so every
rule here can be tested in milliseconds. The orchestrator carries out the Decision.

draft (kept on the conversation between turns):
  stage   open -> collect -> confirm -> done
  goal    reattempt | address | prepaid | rto
  asked   the field we last asked for: day, slot, line1, landmark, pincode
  day, slot, line1, landmark, pincode     what the customer has given so far
  misses  how many times in a row we did not understand
"""
from dataclasses import dataclass, field
from datetime import timedelta

from . import address, schedule
from .signals import NO, YES, Signals

MAX_MISSES = 3


@dataclass
class Context:
    reason: str
    brand: str
    amount: int
    is_prepaid: bool
    city: str
    allowed: list
    booked: tuple = None  # (date iso, slot) already in the TMS
    check_pincode: callable = None  # pincode -> True / False / None (TMS unreachable)
    classify: callable = None  # text, last question -> label dict or None


@dataclass
class Decision:
    draft: dict
    say: list = field(default_factory=list)  # [(template key, values)]
    writes: list = field(default_factory=list)  # [(action, payload)] in order
    opt_out: bool = False
    close: bool = False
    handoff: str = ""
    no_attempt: bool = False  # customer says the courier never came


def new_draft():
    return {"stage": "open", "goal": "", "asked": "", "misses": 0}


def decide(draft, text, ctx):
    d = Decision(draft=dict(draft or new_draft()))
    s = Signals(text, d.draft.get("asked", ""))
    if s.is_empty and ctx.classify and not d.draft.get("asked") in ("line1", "landmark", "pincode"):
        _apply_label(s, ctx.classify(text, d.draft.get("asked") or d.draft.get("goal")))

    if s.stop:  # beats everything else, whatever stage we are in
        d.opt_out = True
        return d
    asks_human = s.human and not s.discount  # "ask your manager for a discount" is about the discount
    if asks_human or ((s.already_got or s.already_paid) and not s.refuse):
        reason = "asked for a person" if asks_human else "says already received" if s.already_got else "says already paid"
        return _handoff(d, reason)
    if s.no_attempt:
        d.no_attempt = True
        d.say.append(("sorry_no_attempt", {}))

    before = dict(d.draft)
    if d.draft["stage"] == "confirm":
        _on_confirm(d, s, ctx)
    else:
        _on_open(d, s, ctx)
    understood = d.writes or d.close or d.handoff or not s.is_empty or d.draft.get("goal") != before.get("goal")
    d.draft["misses"] = 0 if understood else before.get("misses", 0) + 1
    if d.draft["misses"] >= MAX_MISSES:
        d.say.clear()
        return _handoff(d, "agent did not understand 3 messages in a row")
    return d


def _handoff(d, reason):
    d.handoff = reason
    d.say.append(("handoff", {}))
    return d


def _apply_label(s, label):
    """Let the LLM's label stand in for the signals the rules did not find."""
    if not label:
        return
    flag = {
        "deliver": "want", "wrong_address": "wrong_address", "pay_online": "pay_online", "refuse": "refuse",
        "discount_or_refund": "discount", "stop_messages": "stop", "abuse": "abuse", "wants_human": "human",
        "question": "which", "yes": "yes", "no": "no",
    }.get(label["intent"])
    if flag:
        setattr(s, flag, True)
    offset = label.get("day_offset")
    if label["intent"] == "deliver" and offset is not None and 0 <= offset <= 14:
        s.when.day = schedule.ist_now().date() + timedelta(days=offset)
    if label["intent"] == "deliver" and label.get("slot"):
        s.when.slot = label["slot"]


# --- stage: we have read a plan back and wait for a yes ---


def _on_confirm(d, s, ctx):
    draft, goal = d.draft, d.draft["goal"]
    wants_out = (s.refuse or s.not_ordered) and not s.when and not s.address

    if s.discount:
        d.say.append(("no_promise_short", {}))
        return _ask_confirm(d, ctx)
    if goal == "rto":
        changed_mind = s.when or s.address or s.wrong_address or s.keep_cash or s.negated_refusal or s.pay_online
        if changed_mind or (s.want and not wants_out and not s.yes):
            draft.update(goal="", stage="collect")
            return _on_open(d, s, ctx)
        if wants_out or (s.yes and not _leads_with_no(s)):
            return _commit(d, ctx)
        if s.no:
            draft.update(goal="reattempt", stage="collect")
            return _next_question(d, ctx)
        return _side_talk(d, s, ctx) or _ask_confirm(d, ctx)

    if wants_out:
        draft.update(goal="rto")
        return _ask_confirm(d, ctx)
    if goal != "prepaid" and s.pay_online:
        draft.update(goal="prepaid")
        return _next_question(d, ctx)
    if goal == "prepaid" and s.keep_cash and not s.pay_online:
        draft.update(goal="reattempt")
        _merge(draft, s)
        return _next_question(d, ctx)
    if _merge(draft, s):
        return _next_question(d, ctx)  # anything new is read back again before we write
    if s.wrong_address and goal != "address":
        draft.update(goal="address")
        return _next_question(d, ctx)
    agrees = s.yes or s.want or (goal == "prepaid" and s.pay_online) or s.address_fine or bool(s.when) or bool(s.address)
    if agrees and not _leads_with_no(s):
        return _commit(d, ctx)
    if s.no:
        if goal == "address":
            draft.update(stage="collect", asked="line1")
            d.say.append(("what_to_change", {}))
            return None
        for key in ("day", "slot"):
            draft.pop(key, None)
        draft.update(goal="reattempt", stage="collect")
        return _next_question(d, ctx)
    return _side_talk(d, s, ctx) or _ask_confirm(d, ctx)


def _leads_with_no(s):
    """"no, wrong" is a no; "yes no problem" is a yes: whichever word comes first decides."""
    if not s.no:
        return False
    first_no, first_yes = NO.search(s.text), YES.search(s.text)
    return bool(first_no) and (not first_yes or first_no.start() < first_yes.start())


# --- every other stage ---


def _on_open(d, s, ctx):
    draft = d.draft
    wants_out = (s.refuse or s.not_ordered) and not s.when and not s.address and not s.keep_cash
    finished = draft["stage"] == "done"

    if s.discount and not (s.when or s.address):
        d.say.append(("no_promise", {}))
        draft.update(stage="collect", goal="", asked="", offered_return=True)
        return None
    if s.discount:
        d.say.append(("no_promise_short", {}))
    if wants_out:
        draft.update(goal="rto")
        # We just asked "deliver again, or return it?" and they said "yes, return it": that is the confirmation.
        if draft.pop("offered_return", False) and s.yes and not _leads_with_no(s) and "rto" in ctx.allowed:
            return _commit(d, ctx)
        return _ask_confirm(d, ctx)
    if s.address or s.wrong_address:
        draft["goal"] = "address"
        _merge(draft, s)
        return _next_question(d, ctx)
    if s.pay_online:
        if ctx.is_prepaid:
            d.say.append(("done_prepaid", {}))
            return None
        draft["goal"] = "prepaid"
        _merge(draft, s)
        return _next_question(d, ctx)
    if s.abuse and not (s.want or s.keep_cash or s.no_attempt or s.when.slot):
        d.close = True
        draft["closed"] = True
        d.say.append(("close_politely", {}))
        return None
    if s.when:
        if draft["goal"] != "address" or draft["stage"] == "done":
            draft["goal"] = "reattempt"
        if finished:
            draft.pop("day", None), draft.pop("slot", None)
        _merge(draft, s)
        return _next_question(d, ctx)
    if _side_talk(d, s, ctx):
        return None
    if finished or draft.get("optional"):
        if s.want or s.wrong_address or s.address_fine:
            draft.update(goal="reattempt", stage="collect")
            return _next_question(d, ctx)
        d.say.append(("welcome", {}) if (s.yes or s.thanks or s.no) else ("redirect", {}))
        return None
    if s.no_cash and not s.want:
        d.say.append(("open_COD_NOT_READY", {}))
        draft["stage"] = "collect"
        return None
    if s.want or s.yes or s.address_fine or s.keep_cash or s.no_attempt or s.negated_refusal:
        needs_address = ctx.reason == "ADDRESS_ISSUE" and not (s.address_fine or s.no_attempt or draft.get("line1"))
        draft["goal"] = draft["goal"] or ("address" if needs_address else "reattempt")
        return _next_question(d, ctx)
    if draft["goal"] in ("address", "reattempt") and draft["asked"] and not s.no:
        d.say.append(("redirect", {})) if s.is_empty else _next_question(d, ctx)
        return None
    if s.no and draft["stage"] == "open" and ctx.reason in ("CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED"):
        draft["goal"] = "rto"  # "do you still want it?" - "no"
        return _ask_confirm(d, ctx)
    if s.thanks:
        d.say.append(("welcome", {}))
        return None
    if draft.get("closed"):  # we said goodbye to an angry customer; do not start pitching again
        d.close = True
        d.say.append(("close_politely", {}))
        return None
    d.say.append(("redirect", {}))
    draft["offered_return"] = True
    return None


def _side_talk(d, s, ctx):
    """Questions about the parcel or about us. Answer, then repeat what we were asking."""
    if s.abuse and d.draft["stage"] == "confirm" and not s.yes:
        d.close = True
        d.say.append(("close_politely", {}))
        return True
    if not (s.who or s.which or s.how_much or s.when_q or s.greeting):
        return False
    if s.when_q and ctx.booked:
        d.say.append(("already_booked", {"day": ctx.booked[0], "slot": ctx.booked[1]}))
        return True
    if s.who or s.which or s.how_much:
        d.say.append(("about", {}))
    if d.draft["stage"] == "confirm":
        _ask_confirm(d, ctx)
    elif d.draft["goal"] and d.draft["stage"] != "done":
        _next_question(d, ctx)
    elif s.when_q:
        d.say.append(("and_when", {}))
    else:
        d.say.append((f"open_{ctx.reason}", {}))
    return True


# --- collecting ---


def _merge(draft, s):
    """Copy new facts into the draft. True if anything actually changed."""
    old = {k: draft.get(k) for k in ("day", "slot", "line1", "landmark", "pincode", "bad_pincode")}
    a, w = s.address, s.when
    if a:
        if draft["goal"] != "address":
            draft["goal"] = "address"
        if a.line1:
            draft["line1"] = address.merge_line1(draft.get("line1", ""), a.line1, a.house_only)
        if a.landmark:
            draft["landmark"] = a.landmark
        if a.pincode:
            draft["pincode"] = a.pincode
            draft.pop("bad_pincode", None)
        elif a.bad_pincode:
            draft["bad_pincode"] = a.bad_pincode
            draft.pop("pincode", None)
    if w:
        if w.day:
            draft["day"] = w.day.isoformat()
        if w.slot:
            draft["slot"] = w.slot
        elif w.negated_slot and w.negated_slot == draft.get("slot"):
            draft.pop("slot")
        if w.too_far:
            draft["day"] = (schedule.ist_now().date() + timedelta(days=7)).isoformat()
        if w.asap and not w.day:
            first = schedule.open_days()[0]
            draft["day"], draft["slot"] = first.isoformat(), w.slot or schedule.earliest_open_slot(first)
        if w.anytime and not draft.get("slot"):
            day = w.day or (schedule.as_date(draft["day"]) if draft.get("day") else schedule.nearest_open_day(schedule.ist_now().date()))
            draft["day"], draft["slot"] = day.isoformat(), schedule.earliest_open_slot(day) or "morning"
    return any((draft.get(k) or "") != (v or "") for k, v in old.items())


def _next_question(d, ctx):
    """Ask for the first missing thing, or read the full plan back."""
    draft = d.draft
    draft["stage"] = "collect"
    draft.pop("optional", None)
    if draft["goal"] == "address":
        missing = _missing_address_part(d, ctx)
        if missing:
            draft["asked"] = missing
            return None
    if draft["goal"] == "reattempt" or draft.get("day") or draft.get("slot"):
        only_extra = draft["goal"] in ("address", "prepaid")  # the slot is a bonus here, do not insist on it
        if only_extra and not (draft.get("day") and draft.get("slot")):
            return _ask_confirm(d, ctx)
        if not _settle_day_and_slot(d):
            return None
    return _ask_confirm(d, ctx)


def _missing_address_part(d, ctx):
    draft = d.draft
    if draft.get("bad_pincode"):
        d.say.append(("bad_pincode", {"pincode": draft.pop("bad_pincode")}))
        return "pincode"
    pincode = draft.get("pincode")
    if pincode and draft.get("pincode_ok") != pincode:
        serviceable = ctx.check_pincode(pincode) if ctx.check_pincode else None
        if serviceable is False:
            draft.pop("pincode")
            draft["rejected_pincodes"] = draft.get("rejected_pincodes", 0) + 1
            d.say.append(("unserviceable", {"pincode": pincode}))
            return "pincode"
        if serviceable:
            draft["pincode_ok"] = pincode
        # None: TMS did not answer. Go on; the TMS checks the pincode again when we write.
    if not any(draft.get(k) for k in ("line1", "landmark", "pincode")):
        d.say.append(("ask_address", {}))
        return "line1"
    if not draft.get("line1") or not address.has_house_number(draft["line1"]):
        if draft.get("line1") and draft.get("asked") == "line1":
            pass  # asked once already; some houses really have no number
        else:
            d.say.append(("ask_line1", {}))
            return "line1"
    for part in ("landmark", "pincode"):
        if not draft.get(part):
            d.say.append((f"ask_{part}", {}))
            return part
    return ""


def _settle_day_and_slot(d):
    """True when we hold a day and slot the TMS will accept."""
    draft = d.draft
    if not draft.get("day"):
        draft["asked"] = "day"
        d.say.append(("ask_day" if draft.get("slot") else "ask_day_slot", {}))
        return False
    day, slot = schedule.as_date(draft["day"]), draft.get("slot")
    issue = schedule.problem_with(day, slot)
    if issue:
        better = schedule.nearest_open_day(day, slot)
        draft["day"] = better.isoformat()
        d.say.append(({"sunday": "no_sunday"}.get(issue, issue), {}))
        if slot:
            draft.update(stage="confirm", asked="")
            d.say.append(("offer_instead", {"day": better, "slot": slot}))
            return False
    if not slot:
        draft["asked"] = "slot"
        d.say.append(("ask_slot", {"day": draft["day"]}))
        return False
    return True


def _ask_confirm(d, ctx):
    """Read the plan back. Nothing is written to the TMS before the customer says yes to this."""
    draft = d.draft
    goal = draft["goal"]
    if goal not in ctx.allowed:
        return _handoff(d, f"{ctx.brand} does not let the agent do: {goal}") and None
    draft.update(stage="confirm", asked="")
    if goal == "reattempt":
        if ctx.booked == (draft["day"], draft["slot"]):
            draft["stage"] = "done"
            d.say.append(("already_booked", {"day": draft["day"], "slot": draft["slot"]}))
            return None
        d.say.append(("confirm_reattempt", {"day": draft["day"], "slot": draft["slot"]}))
        return None
    d.say.append((f"confirm_{goal}", {k: draft.get(k, "") for k in ("line1", "landmark", "pincode")} if goal == "address" else {}))
    if goal != "rto" and draft.get("day") and draft.get("slot"):
        d.say.append(("and_deliver", {"day": draft["day"], "slot": draft["slot"]}))
    return None


def _commit(d, ctx):
    """The customer said yes: turn the draft into TMS writes."""
    draft, goal = d.draft, d.draft["goal"]
    has_slot = bool(draft.get("day") and draft.get("slot"))
    if goal != "rto" and has_slot and schedule.problem_with(schedule.as_date(draft["day"]), draft["slot"]):
        return _next_question(d, ctx)  # the yes came too late, e.g. after midnight
    if goal == "address":
        d.writes.append(("address", {
            "line1": draft["line1"], "landmark": draft["landmark"], "pincode": draft["pincode"],
            "city": address.city_for(draft["pincode"], ctx.city),
        }))
    elif goal == "prepaid":
        d.writes.append(("prepaid", {"mode": "prepaid"}))
    elif goal == "rto":
        d.writes.append(("rto", {"reason": "Customer confirmed return on chat"}))
    if goal == "reattempt" or (goal in ("address", "prepaid") and has_slot and "reattempt" in ctx.allowed):
        d.writes.append(("reattempt", {"date": draft["day"], "slot": draft["slot"], "note": "Confirmed by customer on chat"}))
    draft.update(stage="done", asked="")
    return None
