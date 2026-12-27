"""Voice calls: turn what the customer said into text, and decide whether it was meant for us.

Whisper (on Groq) detects the language itself. The audio is sent once and never stored. Two models are
tried because each has its own small free limit. When both fail, the browser's own recogniser takes over.
"""
import logging
import re
from difflib import SequenceMatcher

import requests
from django.conf import settings

from ..agent import consent
from ..agent.masking import mask_for_llm
from ..agent.signals import normalise
from ..models import LlmCall

log = logging.getLogger(__name__)

URL = "https://api.groq.com/openai/v1/audio/transcriptions"
MAX_BYTES = 1_000_000  # 30 seconds of 16 kHz mono
SHORT = 2.0  # seconds with the pauses around it, so about one of speech; too little to tell "haan" from "huh", so trust the language we already speak
CODES = {"en": "en", "hinglish": "hi", "hi": "hi", "ta": "ta"}
NAMES = {"english": "en", "hindi": "hi", "tamil": "ta"}
# Shows Whisper how we want mixed speech written: Hindi in Devanagari, English words in English letters.
HINT = "Dellivery call: कल evening में, Wednesday को afternoon, deliver कर दो, address, flat number, pincode, cash नहीं है, online payment, parcel, return, message, please।"
# What Whisper "hears" in noise. Never real answers to a courier.
_GHOST = re.compile(r"^(?:you|bye|thank you (?:so much )?for watching|thanks for watching|please subscribe|झाल(?: झाल)*)$", re.I)


http = requests.Session()  # keeps the connection open: a new one costs a third of a second on every turn


class Unavailable(Exception):
    """No key, limit used up, timeout: use the browser's recogniser instead."""


def available():
    return bool(settings.VOICE_STT and settings.GROQ_API_KEY)


def transcribe(audio, seconds, conversation):
    """The customer's words, or "" when it was only noise."""
    if not available():
        raise Unavailable
    current = CODES[conversation.language]
    body = _ask(audio, seconds, conversation, current if seconds < SHORT else "")
    if not seconds < SHORT and body.get("language", "").lower() not in NAMES:
        # Spoken Hindi is sometimes taken for Urdu and written in Arabic letters. Ask again, this time for Hindi.
        body = _ask(audio, seconds, conversation, "ta" if current == "ta" else "hi")
    return "" if _is_noise(body) else tidy(body.get("text", ""))


def _ask(audio, seconds, conversation, language):
    data = {"response_format": "verbose_json", "temperature": "0", "prompt": HINT}
    if language:
        data["language"] = language
    for model in settings.GROQ_STT_MODELS:
        record = LlmCall(conversation=conversation, model=model, prompt=f"[voice, {seconds:.1f} seconds]")
        try:
            response = http.post(
                URL, headers={"Authorization": f"Bearer {settings.GROQ_API_KEY}"},
                files={"file": ("turn.wav", audio, "audio/wav")}, data={**data, "model": model}, timeout=6,
            )
            response.raise_for_status()
            body = response.json()
            record.response = mask_for_llm(body.get("text", ""), conversation.shipment.customer_name.split())
            return body
        except (requests.RequestException, ValueError) as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            record.error = f"{type(exc).__name__} {status or ''}".strip()
            log.warning("speech to text failed on %s: %s", model, record.error)
        finally:
            record.save()
    raise Unavailable


def _is_noise(body):
    text = re.sub(r"[^\w\s]", "", body.get("text", "")).strip()
    part = (body.get("segments") or [{}])[0]
    silent = part.get("no_speech_prob") or 0
    if not text or "Dellivery call" in text or _GHOST.search(text):
        return True
    if text.lower() == "thank you" and silent > 0.2:
        return True
    return silent > 0.6 or (part.get("avg_logprob") or 0) < -1


_DIGITS = str.maketrans("०१२३४५६७८९௦௧௨௩௪௫௬௭௮௯", "0123456789" * 2)


def tidy(text):
    """Numbers the way people type them: "5,60,038", "5 6 0 0 3 8" and "५६००३८" are all 560038."""
    text = text.strip().translate(_DIGITS)
    text = re.sub(r"(?<![\d,])\d{1,3}(?:,\d{2,3})+(?![\d,])", lambda m: m[0].replace(",", ""), text)
    text = re.sub(r"(?<!\d)\d(?:[ ,-]{1,2}\d){3,}(?!\d)", lambda m: re.sub(r"\D", "", m[0]), text)
    return re.sub(r"(?<!\d)(\d{2,3})[ -](\d{2,3})(?:[ -](\d{2}))?(?!\d)", lambda m: "".join(filter(None, m.groups())) if len("".join(filter(None, m.groups()))) == 6 else m[0], text)


def is_echo(text, spoken):
    """The microphone picked up our own voice: a long piece of what we were just saying."""
    heard, ours = (re.findall(r"[^\s.,!?।:]+", t.lower()) for t in (text, spoken))
    same = SequenceMatcher(None, heard, ours, autojunk=False).find_longest_match().size
    return same >= max(4, 0.7 * len(heard))


def is_listening_noise(text):
    """"Haan, haan" or "hmm" while we are still talking means "go on". It must never confirm a plan
    the customer has not heard to the end."""
    return consent.is_bare_yes(re.sub(r"[.,!।]", " ", normalise(text)))
