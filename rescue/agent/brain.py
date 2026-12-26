"""The conversation policy: given what we know and one new message, decide what to do.

Pure logic. It never touches the database, the TMS or the network (callables are passed in), so every
rule here can be tested in milliseconds. The orchestrator carries out the Decision.

draft (kept on the conversation between turns):
  stage   open -> collect -> confirm -> done
  goal    reattempt | address | prepaid | rto
  asked   the field we last asked for: day, slot, line1, landmark, pincode
  day, slot, line1, landmark, pincode     what the customer has given so far
  note    a request to pass to the courier, e.g. "call before coming"
  nobody_came  the customer says there was no attempt; goes to the courier with the booking
  misses  how many messages in a row got us nowhere
  handed_over  our last words were "a person will reply", so "ok" answers that and not an older plan
"""
from dataclasses import dataclass, field
from datetime import timedelta

from . import address, consent, schedule
from .signals import NOT_ORDERED, RETURN_WORD, REFUSE, Signals

REASONS = ("CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE", "FUTURE_DELIVERY_REQUESTED", "CUSTOMER_REFUSED", "COD_NOT_READY")
MAX_MISSES = 3
PLAN = ("goal", "stage", "asked", "day", "slot", "line1", "landmark", "pincode", "note")


@dataclass
class Context:
    reason: str
    brand: str
    amount: int
    payment: str  # COD, PREPAID or PREPAID_PENDING
    city: str
    allowed: list
    has_link: bool = False  # a payment link exists
    booked: tuple = None  # (date iso, slot) already in the TMS
    returning: bool = False  # the TMS already has it as a return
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
    answered: bool = False  # we answered a question, so repeating ourselves is fine


def new_draft():
    return {"stage": "open", "goal": "", "asked": "", "misses": 0}


def opening(ctx):
    """First question, by failure reason. Never offers something the TMS or the brand rules out."""
    draft = new_draft()
    if ctx.returning:
        draft.update(stage="done", goal="rto")
        return [("already_returning", {})], draft
    if ctx.booked:
        draft.update(stage="done", goal="reattempt", day=ctx.booked[0], slot=ctx.booked[1])
        return [("open_booked", {"day": ctx.booked[0], "slot": ctx.booked[1]})], draft
    needs = {"ADDRESS_ISSUE": "address", "CUSTOMER_REFUSED": "rto"}.get(ctx.reason, "reattempt")
    key = f"open_{ctx.reason}"
    if ctx.reason == "COD_NOT_READY" and (ctx.payment != "COD" or "prepaid" not in ctx.allowed):
        key = "open_COD_cash_only" if ctx.payment == "COD" else "open_other"
    elif needs not in ctx.allowed:
        key = "open_other"
    if key == "open_ADDRESS_ISSUE":
        draft.update(stage="collect", goal="address", asked="line1")
    return [(key, {})], draft


def decide(draft, text, ctx):
    d = Decision(draft=dict(draft or new_draft()))
    offered_return = d.draft.pop("offered_return", False)  # only counts for the very next message
    correcting = d.draft["stage"] in ("confirm", "done") and d.draft.get("line1")
    asked = "correction" if correcting else d.draft.get("asked", "")
    s = Signals(text, asked)
    if s.is_empty and ctx.classify and asked not in ("line1", "landmark", "pincode") and not address.is_sensitive(text):
        _apply_label(s, ctx.classify(text, asked or d.draft.get("goal")))

    if s.stop:  # beats everything else, whatever stage we are in
        d.opt_out = True
        return d
    asks_human = s.human and not s.discount  # "ask your manager for a discount" is about the discount
    if asks_human or ((s.already_got or s.already_paid) and not s.refuse):
        reason = "asked for a person" if asks_human else "says already received" if s.already_got else "says already paid"
        return _handoff(d, reason)
    if d.draft.pop("handed_over", False) and _just_acknowledges(s):
        d.draft["handed_over"] = d.answered = True
        d.say.append(("handoff_wait", {}))
        return d
    if s.no_attempt:
        d.no_attempt = True
        d.draft["nobody_came"] = True
        d.say.append(("sorry_no_attempt", {}))
    if s.when.outside:
        d.say.append((s.when.outside, {}))
    if s.note:
        d.draft["note"] = s.note

    before = {k: d.draft.get(k) for k in PLAN}
    if d.draft["stage"] == "confirm":
        _on_confirm(d, s, ctx)
    else:
        _on_open(d, s, ctx, offered_return)
    _count_misses(d, s, before)
    return d


def _count_misses(d, s, before):
    """Asking the same thing again and again helps nobody: after three tries a person takes over."""
    moved = d.writes or d.close or d.handoff or d.answered or before != {k: d.draft.get(k) for k in PLAN}
    if d.draft["stage"] == "done":
        moved = moved or not s.is_empty
    d.draft["misses"] = 0 if moved else d.draft.get("misses", 0) + 1
    if d.draft["misses"] >= MAX_MISSES:
        d.say.clear()
        _handoff(d, "three messages in a row without progress")


def _just_acknowledges(s):
    """"Ok", "thanks", "ok, I will wait": nothing new for us to act on."""
    if s.when or s.address or s.refuse or s.want:
        return False
    return consent.is_bare_yes(s.text) or s.thanks or consent.is_waiting(s.text)


def _handoff(d, reason):
    d.handoff = reason
    d.draft["handed_over"] = True
    d.say.append(("handoff", {}))
    return d


def _apply_label(s, label):
    """Let the LLM's label stand in for the signals the rules did not find. It can never confirm a
    plan by itself: consent.read works on the customer's words only."""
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


def _wants_out(s):
    return (s.refuse or s.not_ordered) and not s.when and not s.address and not s.keep_cash


# --- stage: we have read a plan back and wait for a yes ---


def _on_confirm(d, s, ctx):
    draft, goal = d.draft, d.draft["goal"]
    was_rejected = draft.pop("rejected", False)  # "yes" to "what should I correct?" is not a yes to the old plan
    answer = consent.read(s.words_left, goal, (REFUSE, NOT_ORDERED), same_plan=bool(s.when or s.address), has_note=bool(s.note))

    if s.discount:
        d.say.append(("no_promise", {}))
        if _wants_out(s):
            draft["goal"] = "rto"
        return _ask_confirm(d, ctx)
    if goal == "rto":
        return _on_confirm_return(d, s, ctx, answer)
    if _wants_out(s):
        draft["goal"] = "rto"
        return _ask_confirm(d, ctx)
    if goal != "prepaid" and s.pay_online:
        draft["goal"] = "prepaid"
        _merge(draft, s)
        return _next_question(d, ctx)
    if goal == "prepaid" and s.keep_cash:
        draft["goal"] = "reattempt"
        _merge(draft, s)
        return _next_question(d, ctx)
    if not (s.when and answer == consent.UNCLEAR and s.when_q) and _merge(draft, s):
        return _next_question(d, ctx)  # anything new is read back again before we write
    if s.wrong_address and goal != "address":
        draft["goal"] = "address"
        return _next_question(d, ctx)
    if s.when.outside:  # "yes, 9 pm" is not a yes to 4-8
        return _ask_confirm(d, ctx)
    if answer == consent.YES and not was_rejected:
        return _commit(d, ctx)
    if answer == consent.NO:
        return _start_over(d, ctx)
    if _side_talk(d, s, ctx):
        return None
    if consent.is_waiting(s.text):
        d.answered = True
        d.say.append(("take_your_time", {}))
        return None
    return _ask_confirm(d, ctx)


def _on_confirm_return(d, s, ctx, answer):
    changed_mind = s.when or s.address or s.wrong_address or s.keep_cash or s.negated_refusal or s.pay_online
    if changed_mind or (s.want and not _wants_out(s) and answer != consent.YES):
        d.draft.update(goal="", stage="collect")
        return _on_open(d, s, ctx)
    if answer == consent.YES:
        return _commit(d, ctx)
    if answer == consent.NO:
        d.draft.update(goal="reattempt", stage="collect")
        return _next_question(d, ctx)
    if _side_talk(d, s, ctx):
        return None
    if consent.is_waiting(s.text):
        d.answered = True
        d.say.append(("take_your_time", {}))
        return None
    return _ask_confirm(d, ctx)


def _start_over(d, ctx):
    """They said the plan is wrong but not what is right."""
    draft = d.draft
    if draft["goal"] == "address":
        d.answered = draft["rejected"] = True
        d.say.append(("what_to_change", {}))
        return None
    for key in ("day", "slot"):
        draft.pop(key, None)
    draft.update(goal="reattempt", stage="collect")
    return _next_question(d, ctx)


# --- every other stage ---


def _on_open(d, s, ctx, offered_return=False):
    draft = d.draft
    finished = draft["stage"] == "done"

    if s.discount:
        d.say.append(("no_promise", {}))
        if not (_wants_out(s) or s.when or s.address):
            d.say.append(("deliver_or_return", {}))
            draft.update(stage="collect", goal="", asked="", offered_return=True)
            return None
    if _wants_out(s):
        draft["goal"] = "rto"
        # We just asked "deliver again, or return it?" and they said "yes, return it": that is the confirmation.
        said_yes = consent.read(s.words_left, "rto", (REFUSE, NOT_ORDERED)) == consent.YES
        if offered_return and said_yes and consent.leads_with_yes(s.text) and RETURN_WORD.search(s.text) and "rto" in ctx.allowed and not ctx.returning:
            return _commit(d, ctx)
        return _ask_confirm(d, ctx)
    if s.address or s.wrong_address:
        draft["goal"] = "address"
        _merge(draft, s)
        return _next_question(d, ctx)
    if s.pay_online:
        if ctx.payment != "COD":
            d.answered = True
            d.say.append(("pay_here" if ctx.has_link else "already_prepaid", {}))
            return None
        draft["goal"] = "prepaid"
        _merge(draft, s)
        return _next_question(d, ctx)
    if s.abuse and not (s.want or s.keep_cash or s.no_attempt or s.when.slot):
        return _goodbye(d)
    if s.when:
        return _on_when(d, s, ctx, finished)
    if s.wants_time_to_think:
        d.answered = True
        d.say.append(("take_your_time", {}))
        return None
    if _side_talk(d, s, ctx):
        return None
    if finished or draft.get("optional"):
        return _after_booking(d, s, ctx)
    if s.no_cash and not s.want and "prepaid" in ctx.allowed and ctx.payment == "COD":
        d.say.append(("open_COD_NOT_READY", {}))
        draft["stage"] = "collect"
        return None
    if draft["goal"] == "address" and draft["asked"]:
        return _no_address_given(d, s, ctx)
    if s.want or s.yes or s.address_fine or s.keep_cash or s.no_attempt or s.negated_refusal:
        if draft["asked"] in ("day", "slot") and draft["goal"] == "reattempt":
            return _propose(d, ctx)  # "ok" is no answer to "which day?", so offer one they can say yes to
        draft["goal"] = draft["goal"] or "reattempt"
        return _next_question(d, ctx)
    if consent.is_bare_no(s.text) and (draft["asked"] == "day" or ctx.reason in ("CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED")):
        draft["goal"] = "rto"  # "do you still want it?" - "no"
        return _ask_confirm(d, ctx)
    if s.thanks:
        d.say.append(("welcome", {}))
        return None
    if draft.get("closed"):  # we said goodbye to an angry customer; do not start pitching again
        return _goodbye(d)
    d.say.append(("redirect", {}))
    draft["offered_return"] = True
    return None


def _on_when(d, s, ctx, finished):
    """A day or a time, from anywhere but the confirm step."""
    draft = d.draft
    if draft["goal"] != "address" or finished:
        draft["goal"] = "reattempt"
    if finished and s.when.day:
        draft.pop("day", None), draft.pop("slot", None)  # a new day starts a new plan; "make it evening" keeps the day
    _merge(draft, s)
    if draft["goal"] == "address" and draft["asked"] == "line1" and not draft.get("line1"):
        return _no_address_given(d, s, ctx)
    return _next_question(d, ctx)


def _no_address_given(d, s, ctx):
    """We asked for an address and got something else. Ask once more, then accept that it is right."""
    draft = d.draft
    if draft["asked"] == "landmark" and s.no:
        draft["landmark"] = ""  # some homes have none, and the TMS does not insist
        return _next_question(d, ctx)
    insists = draft.get("asked_twice") and (s.when or s.yes or s.want)
    if not draft.get("line1") and (s.address_fine or insists or s.no_attempt):
        draft["goal"] = "reattempt"
        return _next_question(d, ctx)
    if draft["asked"] == "line1" and not draft.get("asked_twice"):
        draft["asked_twice"] = True
        d.answered = True
        d.say.append(("ask_address_or_same", {}))
        return None
    d.say.append((f"ask_{draft['asked']}", {}))
    return None


def _after_booking(d, s, ctx):
    draft = d.draft
    if consent.asks_for_change(s.text):
        for key in ("day", "slot"):
            draft.pop(key, None)
        draft["goal"] = "reattempt"
        return _next_question(d, ctx)
    if s.want or s.wrong_address or s.address_fine:
        draft.update(goal="reattempt", stage="collect")
        return _next_question(d, ctx) if not ctx.booked else _restate_booking(d, ctx)
    if s.yes or s.thanks or s.no:
        d.say.append(("welcome", {}))
        return None
    if ctx.booked:
        return _restate_booking(d, ctx)
    d.say.append(("already_returning", {}) if ctx.returning else ("redirect", {}))
    return None


def _restate_booking(d, ctx):
    d.draft.update(stage="done", asked="")
    d.say.append(("already_booked", {"day": ctx.booked[0], "slot": ctx.booked[1]}))
    return None


def _goodbye(d):
    d.close = True
    d.draft["closed"] = True
    d.say.append(("close_politely", {}))
    return True


def _side_talk(d, s, ctx):
    """Questions about the parcel or about us. Answer, then repeat what we were asking."""
    if s.abuse and d.draft["stage"] == "confirm" and not s.yes:
        return _goodbye(d)
    if not (s.who or s.which or s.how_much or s.when_q or s.greeting or s.ask_team):
        return False
    d.answered = not s.greeting
    if s.when_q and ctx.booked:
        d.say.append(("already_booked", {"day": ctx.booked[0], "slot": ctx.booked[1]}))
        return True
    if s.ask_team:
        d.say.append(("ask_team", {}))
    else:
        _answer(d, s, ctx)
    if d.draft["stage"] == "confirm":
        _ask_confirm(d, ctx)
    elif d.draft["stage"] == "done":
        if not d.say and ctx.booked:
            _restate_booking(d, ctx)
        elif not d.say:
            d.say.append(("welcome", {}))
    elif d.draft["goal"] == "address" and d.draft["asked"]:
        d.say.append(("ask_address" if d.draft["asked"] == "line1" else f"ask_{d.draft['asked']}", {}))
    elif d.draft["goal"]:
        _next_question(d, ctx)
    elif s.when_q:
        d.say.append(("and_when", {}))
    elif d.answered and not (ctx.booked or ctx.returning):
        d.say.append(_short_question(ctx))
    else:
        d.say += opening(ctx)[0]
    return True


def _answer(d, s, ctx):
    """Answer exactly what was asked, not everything we know about the parcel."""
    if s.who:
        d.say.append(("who_we_are", {}))
    if s.which:
        d.say.append(("which_item", {}))
    if s.how_much:
        waiting = ctx.payment == "PREPAID_PENDING" and ctx.has_link
        d.say.append(("pay_cash" if ctx.payment == "COD" else "pay_here" if waiting else "pay_nothing", {}))


def _short_question(ctx):
    """The opening question again, without repeating why we wrote."""
    key = opening(ctx)[0][0][0]
    return ({"open_CUSTOMER_REFUSED": "deliver_or_return", "open_COD_NOT_READY": "cash_or_online"}.get(key, "and_when"), {})


# --- collecting ---


def _merge(draft, s):
    """Copy new facts into the draft. True if anything actually changed."""
    keys = ("day", "slot", "line1", "landmark", "pincode", "bad_pincode")
    old = {k: draft.get(k) for k in keys}
    a, w = s.address, s.when
    if a:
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


def _ruled_out(d, ctx):
    """Hand over as soon as we know the customer wants something the agent may not do."""
    goal = d.draft["goal"]
    if ctx.returning:
        if goal == "rto":
            d.draft.update(stage="done", asked="")
            d.say.append(("already_returning", {}))
        else:
            _handoff(d, "wants the parcel, but it is already on its way back")
        return True
    if goal not in ctx.allowed:
        _handoff(d, f"{ctx.brand} does not let the agent do: {goal}")
        return True
    return False


def _next_question(d, ctx):
    """Ask for the first missing thing, or read the full plan back."""
    draft = d.draft
    if _ruled_out(d, ctx):
        return None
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
            d.say.append(("unserviceable", {"pincode": pincode}))
            return "pincode"
        if serviceable:
            draft["pincode_ok"] = pincode
        # None: TMS did not answer. Go on; the TMS checks the pincode again when we write.
    if not any(draft.get(k) for k in ("line1", "landmark", "pincode")):
        d.say.append(("ask_address", {}))
        return "line1"
    # Asked for the number once already? Some houses really have none.
    if not draft.get("line1") or (not address.has_house_number(draft["line1"]) and draft.get("asked") != "line1"):
        d.say.append(("ask_line1", {}))
        return "line1"
    if draft.get("landmark") is None:
        d.say.append(("ask_landmark", {}))
        return "landmark"
    if not draft.get("pincode"):
        d.say.append(("ask_pincode", {}))
        return "pincode"
    return ""


def _settle_day_and_slot(d):
    """True when we hold a day and slot the TMS will accept."""
    draft = d.draft
    if not draft.get("day"):
        draft["asked"] = "day"
        after_something = bool(d.say)  # no cheerful "Sure!" right after "no discount" or "sorry"
        d.say.append(("ask_day" if draft.get("slot") else "and_when" if after_something else "ask_day_slot", {}))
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


def _propose(d, ctx):
    """Pick the soonest day and slot and ask for a yes."""
    draft = d.draft
    if _ruled_out(d, ctx):
        return None
    day = schedule.as_date(draft["day"]) if draft.get("day") else schedule.nearest_open_day(schedule.ist_now().date(), draft.get("slot"))
    slot = draft.get("slot") or schedule.earliest_open_slot(day) or "morning"
    draft.update(stage="confirm", asked="", day=day.isoformat(), slot=slot)
    d.say.append(("propose", {"day": day, "slot": slot}))
    return None


def _ask_confirm(d, ctx):
    """Read the plan back. Nothing is written to the TMS before the customer says yes to this."""
    draft = d.draft
    if _ruled_out(d, ctx):
        return None
    goal = draft["goal"]
    draft.update(stage="confirm", asked="")
    if goal == "reattempt":
        if ctx.booked == (draft["day"], draft["slot"]):
            return _restate_booking(d, ctx)
        d.say.append(("confirm_reattempt", {"day": draft["day"], "slot": draft["slot"]}))
        return None
    d.say.append((f"confirm_{goal}", {k: draft.get(k) or "-" for k in ("line1", "landmark", "pincode")} if goal == "address" else {}))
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
            "line1": draft["line1"], "landmark": draft.get("landmark") or "", "pincode": draft["pincode"],
            "city": address.city_for(draft["pincode"], ctx.city),
        }))
    elif goal == "prepaid":
        d.writes.append(("prepaid", {"mode": "prepaid"}))
    elif goal == "rto":
        d.writes.append(("rto", {"reason": "Customer confirmed return on chat"}))
    if goal == "reattempt" or (goal in ("address", "prepaid") and has_slot and "reattempt" in ctx.allowed):
        note = "Confirmed by customer on chat"
        if draft.pop("nobody_came", False):
            note += ". Customer says nobody came last time"
        if draft.get("note"):
            note += ". " + draft.pop("note")
            d.say.append(("noted", {}))
        d.writes.append(("reattempt", {"date": draft["day"], "slot": draft["slot"], "note": note}))
    draft.update(stage="done", asked="")
    return None
