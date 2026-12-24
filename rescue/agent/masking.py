"""PII masking for LLM prompts and logs."""
import logging
import re

_DIGIT = r"[0-9\u0966-\u096F\u0BE6-\u0BEF]"
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)*", re.I)
UPI = re.compile(r"\b[\w.-]{2,}@[a-z]{2,}\b", re.I)
# Indian mobile: 10 digits starting 6-9, optionally +91 / 0, optionally split by spaces or dashes
PHONE = re.compile(rf"(?<!{_DIGIT})(?:\+?91[\s-]?|0)?[6-9\u096C-\u096F\u0BEC-\u0BEF](?:[\s-]?{_DIGIT}){{9}}(?!{_DIGIT})")
PINCODE = re.compile(rf"(?<!{_DIGIT}){_DIGIT}{{3}}\s?{_DIGIT}{{3}}(?!{_DIGIT})")
LONG_NUMBER = re.compile(rf"(?<![\w-]){_DIGIT}{{4,}}(?!{_DIGIT})")
# Our own ids look like phone numbers or pincodes ("DLV0865100000") and are safe to keep.
OUR_IDS = re.compile(r"(\b(?:DLV|NDR)[A-Z0-9]+\b)")


def mask(text, names=()):
    """Replace phones, emails, UPI ids, pincodes and known names with tags."""
    parts = OUR_IDS.split(str(text))
    return "".join(part if i % 2 else _mask(part, names) for i, part in enumerate(parts))


def _mask(text, names):
    text = EMAIL.sub("[EMAIL]", text)
    text = UPI.sub("[EMAIL]", text)
    text = PHONE.sub("[PHONE]", text)
    text = PINCODE.sub("[PINCODE]", text)
    for name in names:
        if len(name) > 1:
            text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", "[NAME]", text, flags=re.I)
    return text


_SPELLED = (
    "zero|oh|one|two|three|four|five|six|seven|eight|nine|double|triple|shunya|ek|do|teen|char|chaar|paanch|panch|chhe|che|saat|aath|nau"
    "|शून्य|एक|दो|तीन|चार|पाँच|पांच|छह|छः|सात|आठ|नौ|டபுள்|ஒன்று|ஒன்னு|இரண்டு|ரெண்டு|மூன்று|மூணு|நான்கு|நாலு|ஐந்து|அஞ்சு|ஆறு|ஏழு|எட்டு|ஒன்பது|பூஜ்யம்"
)
SPELLED_NUMBER = re.compile(rf"(?<!\S)(?:(?:{_SPELLED})[\s,-]+){{3,}}(?:{_SPELLED})(?!\S)", re.I)


def mask_for_llm(text, names=()):
    """Stricter than the log mask: a phone number dictated in words counts too."""
    return SPELLED_NUMBER.sub("[NUMBER]", LONG_NUMBER.sub("[NUMBER]", mask(text, names)))


class MaskingFormatter(logging.Formatter):
    """Last line of defence: every log line is masked, whoever wrote it, tracebacks included."""

    def format(self, record):
        return mask(super().format(record))
