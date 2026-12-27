"""The day and time buttons in the chat, in the customer's language. Shown only while we ask for a day.

A tap sends an ordinary message such as "Mon 28 Dec, evening". The brain reads it like typed text, checks
it again and asks for a yes, so a button cannot book anything by itself or skip a rule.
"""
from . import brain, replies, schedule

TITLE = {
    "en": "Choose a day and time to deliver which suits you best",
    "hinglish": "Delivery ke liye jo din aur time aapko sabse theek lage, woh chuniye",
    "hi": "डिलीवरी के लिए जो दिन और समय आपको सबसे ठीक लगे, वह चुनिए",
    "ta": "உங்களுக்கு மிகவும் வசதியான டெலிவரி நாளையும் நேரத்தையும் தேர்ந்தெடுங்கள்",
}


def message(day, slot, language):
    """What the customer "says" by tapping. tests/test_picker.py proves the agent reads each one back right."""
    return f"{_date(day, language)}, {replies.SLOTS[language][slot].split(' (')[0]}"


def _date(day, language):
    return f"{replies.WEEKDAYS[language][day.weekday()]} {day.day} {replies.MONTHS[language][day.month - 1]}"


def is_asking(draft, ctx):
    """Is our open question "which day?" or "what time?"."""
    if draft.get("stage") == "open":
        return any("{days}" in replies.T[key]["en"] for key, _ in brain.opening(ctx)[0])
    return draft.get("stage") == "collect" and draft.get("asked") in ("day", "slot")


def build(draft, ctx, language):
    """The days we can book, each with its open times. None when we are not asking or may not book."""
    if "reattempt" not in ctx.allowed or ctx.returning or not is_asking(draft, ctx):
        return None
    days = [
        {
            "date": day.isoformat(), "label": _date(day, language),
            "times": [
                {"slot": slot, "label": label, "send": message(day, slot, language)}
                for slot, label in replies.SLOTS[language].items() if not schedule.problem_with(day, slot)
            ],
        }
        for day in schedule.open_days()
    ]
    return {"title": TITLE[language], "chosen": draft.get("day") or "", "days": days} if days else None
