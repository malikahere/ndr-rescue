"""How a chat message sounds on a voice call.

Hinglish is Hindi written in English letters. A Hindi voice spells such words out, so on a call we speak
the Hindi template while the screen keeps the Hinglish text. Prices, times and "reply YES" are reworded too.
"""
import re

from . import replies, schedule

VOICE = {"en": "en-IN", "hinglish": "hi-IN", "hi": "hi-IN", "ta": "ta-IN"}
# Said by the call page itself, between the agent's messages.
PHRASES = {
    "en-IN": {"wait": "One moment please.", "again": "Sorry, I did not catch that. Could you say it again?", "there": "Are you still there?"},
    "hi-IN": {"wait": "एक मिनट रुकिए।", "again": "माफ़ कीजिए, सुनाई नहीं दिया। एक बार फिर बोलिए।", "there": "क्या आप लाइन पर हैं?"},
    "ta-IN": {"wait": "ஒரு நிமிடம்.", "again": "மன்னிக்கவும், கேட்கவில்லை. மீண்டும் சொல்லுங்கள்.", "there": "லைனில் இருக்கிறீர்களா?"},
}
SILENT = {"stop_hint", "call_link"}  # only make sense on a screen

_FULL = dict(zip(
    "Mon Tue Wed Thu Fri Sat Sun Jan Feb Mar Apr Jun Jul Aug Sep Oct Nov Dec".split(),
    "Monday Tuesday Wednesday Thursday Friday Saturday Sunday January February March April June July August September October November December".split(),
))
_OR = {"en": "or", "hi": "या", "ta": "அல்லது"}
_LINK = r"\s*:?\s*https?://\S+"
_RULES = {
    "en": [
        (_LINK, ". The link is in the chat."), (r"₹\s?(\d+)", r"\1 rupees"), (r"\((\d+)-(\d+)\)", r"\1 to \2"),
        (r"\bCOD\b", "cash on delivery"), (r"\b[Rr]eply (?=[A-Z]{2})", "say "), (r"(?<=[^\s\d])/(?=[^\s\d])", " or "),
        (r"\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\b(?= \d)|(?<=\d )(?:Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b", lambda m: _FULL[m[0]]),
    ],
    "hi": [
        (_LINK, "। लिंक चैट में है।"), (r"₹\s?(\d+)", r"\1 रुपये"), (r"\((\d+)-(\d+)\)", r"\1 से \2 बजे"),
        (r"\bCOD\b", "कैश ऑन डिलीवरी"), (r"\bonline\b", "ऑनलाइन"), (r"\bRETURN\b", "रिटर्न"), (r"\bOTP\b", "ओटीपी"),
        (r"\bDellivery\b", "डेलिवरी"), (r"लिखें", "बोलिए"), (r"भेजिए", "बताइए"), (r"(?<=[^\s\d])/(?=[^\s\d])", " या "),
    ],
    "ta": [
        (_LINK, ". லிங்க் சாட்டில் உள்ளது."), (r"₹\s?(\d+)", r"\1 ரூபாய்"), (r"\((\d+)-(\d+)\)", r"\1 முதல் \2 மணி வரை"),
        (r"\bCOD\b", "கேஷ் ஆன் டெலிவரி"), (r"\bonline\b", "ஆன்லைன்"), (r"\bRETURN\b", "ரிட்டர்ன்"), (r"\s*\(landmark\)", ""),
        (r"என அனுப்புங்கள்", "என்று சொல்லுங்கள்"), (r"என அனுப்பினால்", "என்று சொன்னால்"), (r"(?<!\S)அனுப்புங்கள்", "சொல்லுங்கள்"),
        (r"(?<=[^\s\d])/(?=[^\s\d])", " அல்லது "),
    ],
}


def _days(language):
    """"Friday, Saturday or Monday": the dates are read back later, so a list of numbers only slows the call."""
    names = [replies.WEEKDAYS[language][d.weekday()] for d in schedule.open_days()]
    names = [_FULL.get(name, name) for name in names]
    return f"{', '.join(names[:-1])} {_OR[language]} {names[-1]}" if len(names) > 1 else "".join(names)


def render(key, language, **values):
    """The spoken version of one template, or "" when it should not be read out."""
    if key in SILENT:
        return ""
    language = "hi" if language == "hinglish" else language
    text = replies.render(key, language, **{"days": _days(language), **values})
    if key.startswith("hello_"):
        text = text.replace(f" ({values.get('item')})", "")  # one breath: who is calling, about which brand
    for pattern, spoken in _RULES[language]:
        text = re.sub(pattern, spoken, text)
    text = re.sub(r"\s*\(([^()]*)\)", r", \1,", text)  # voices stumble over brackets
    return re.sub(r",\s*(?=[,.?!।:])", "", text).rstrip(",")


def voice_for(text):
    """The voice that can read this text. The script decides, so a person's message works as well."""
    if re.search(r"[\u0B80-\u0BFF]", text):
        return VOICE["ta"]
    return VOICE["hi"] if re.search(r"[\u0900-\u097F]", text) else VOICE["en"]
