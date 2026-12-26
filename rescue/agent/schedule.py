"""Days and slots: reading them from text, and the TMS rules about which ones are bookable.

Rules (brief + sandbox): today to 3 days ahead in IST, no Sundays, morning / afternoon / evening.
The TMS also accepts "this morning" at 9 pm, so refusing slots that have passed is our job.
"""
import re
from datetime import date, datetime, timedelta

from ..clock import ist_now

SLOTS = ["morning", "afternoon", "evening"]
SLOT_CLOSES = {"morning": 11, "afternoon": 15, "evening": 19}  # last hour we still offer it for today
MAX_DAYS = 3

# Word boundaries that also work for Devanagari and Tamil, where \b breaks on vowel signs.
# U+0964/0965 (the danda, a full stop) sit inside the Devanagari block and must stay boundaries.
_LETTER = r"[\w\u0900-\u0963\u0966-\u0DFF]"
L, R = f"(?<!{_LETTER})", f"(?!{_LETTER})"


def words(pattern):
    return re.compile(f"{L}(?:{pattern}){R}", re.I)


# Longest first: "day after tomorrow" must win over "tomorrow".
DAYS = [
    (2, words(
        r"(?:the )?day after (?:tomorrow|tomorow|tommorow|tommorrow|tmrw|tmr|tmw|tom|2moro)|day after|overmorrow"
        r"|par+so+n?|parsoo?n|परसों|परसो"
        r"|नरसों"
        r"|(?:நாளை|நாளைக்கு)\s*மறு\s*(?:நாள்|நாளைக்கு|தினம்)|நாளைமறுநாள்|மறுநாள்|நாளன்னைக்கு|நாளன்னிக்கு|நாளான்னைக்கு|நாளன்னைக்கி|நாளை\s*மறுநா(?:ள்|ளு|ளைக்கு)"
        r"|na+la+i?\s*(?:ku\s*)?maru\s*na+(?:l|al)\w*|na+la+n+[ai]+k+u|naalanaiku|nalannaikku|marunaa?l"
    )),
    (1, words(
        r"tomorrow|tomorow|tommorow|tommorrow|tomorro|tmrw|tmrow|tmr|tmw|tomo|tom|2moro|2mrw|kal|kl|कल"
        r"|நாளை|நாளைக்கு|நாளைக்கி|நாளைக்கே|na+l+a+i(?:k+u|ki|k+i)?|nalaki|naalaki|naalikku"
    )),
    (0, words(r"today|tdy|2day|tonight|aaj|aj|आज|இன்று|இன்னைக்கு|இன்னிக்கு|இன்றைக்கு|இன்னைக்கே|இன்னைக்கி|innai?k+u|in+iku|innaiku|indru")),
]
WEEKDAYS = [
    r"mon(?:day)?|som(?:vaa?r|waa?r)|सोमवार|திங்கள்(?:கிழமை|\s*கிழமை)?|திங்கட்கிழமை|thinga(?:l|tkizhamai)\w*",
    r"tue(?:s|sday)?|mangal(?:vaa?r|waa?r)?|मंगल(?:वार)?|செவ்வாய்(?:க்?கிழமை|\s*கிழமை)?|sevvai\w*",
    r"wed(?:s|nesday)?|budh(?:vaa?r|waa?r)?|बुध(?:वार)?|புதன்(?:கிழமை|\s*கிழமை)?|pudhan\w*|budhan\w*",
    r"thu(?:r|rs|rsday)?|guru(?:vaa?r|waa?r)|bri?haspati(?:vaa?r)?|veer(?:vaa?r)|गुरुवार|गुरूवार|बृहस्पति(?:वार)?|வியாழன்|வியாழக்\s*கிழமை|வியாழக்கிழமை|viyazhan\w*|vyazhan\w*",
    r"fri(?:day)?|shukra?(?:vaa?r|waa?r)|शुक्रवार|வெள்ளி(?:க்?கிழமை|\s*கிழமை)?|velli\w*",
    r"satur(?:day)?|sat|shani(?:vaa?r|waa?r)|शनिवार|சனி(?:க்?கிழமை|\s*கிழமை)?|sani\s?ki\w*",
    r"sun(?:day)?|ravi(?:vaa?r|waa?r)|i?twaa?r|itvaa?r|रविवार|इतवार|ஞாயிறு|ஞாயிற்றுக்\s*கிழமை|ஞாயிற்றுக்கிழமை|nya+yiru|gnayiru",
]
WEEKDAY_RES = [words(p + r"") for p in WEEKDAYS]
SLOT_WORDS = {
    "morning": words(
        r"morn(?:ing)?s?|mrng|mrning|mornin|forenoon|before noon|subah|subha|subeh|savere|sawere|before lunch|முற்பகல்|सुबह|सवेरे|सुबह-सुबह"
        r"|காலை(?:யில்|யிலேயே|ல|லேயே|க்கு|யிலே)?|ka+la+i(?:la|yil|yila)?|kalaila"
    ),
    "afternoon": words(
        r"after\s?noon|aftrnoon|aftn|noon|lunch(?: ?time)?|dopahar|dopeh[ae]r|dophar|dupahar|dopahr|दोपहर|दुपहर"
        r"|மதியம்|மதியமா|லஞ்ச்\S*|மத்தியானமா|மதியத்துக்கு|மதியத்தில்|மத்தியானம்|மதியானம்|பிற்பகல்|பகல்|madh?i?yam|mathiyam|mathiyanam|madhyanam|madhiyanam"
    ),
    "evening": words(
        r"evening|evng|evnin?g?|eve|evening-ish|night|nite|tonight|after (?:office|work)|office ke baad|shaa?m|shaam|sanjh|saanjh|raat"
        r"|शाम|सायं|रात|ऑफिस के बाद"
        r"|மாலை(?:யில்|ல|க்கு|யிலே|யில)?|சாயங்கால\S*|சாயந்திர\S*|சாயந்தர\S*|சாயங்கலம்|ஈவினிங்|மாலையா|இரவு|ராத்திரி|நைட்|ஈவ்னிங்"
        r"|ma+la+i(?:la|yil|yila)?|sa+y+a?ng?ka+lam|sa+yangalam|sayantharam|sa+ya+nga+la+m|saya+nth?i?ra?m|sayandram|evening la|saayandhiram|rathiri|night la"
    ),
}
ANYTIME = words(
    r"any ?time|whenever|any slot|kabhi bhi|kisi bhi (?:time|samay|waqt)|jab chaho|कभी भी|किसी भी समय|எப்ப(?:ோ)? வேணா?(?:லும்|ும்னாலும்)?|எப்போ வேண்டுமானாலும்|எந்த நேரமும்|eppo venalum"
)
ASAP = words(
    r"asap|as soon as possible|immediately|right away|earliest|jald[iy] se jald[iy]|jaldi (?:bhej\w*|la\w*|deliver\w*)|abhi (?:bhej\w*|la\w*|deliver\w*|aa\w*)"
    r"|जल्दी से जल्दी|जल्द से जल्द|अभी (?:भेज\S*|ला\S*)|சீக்கிரம்(?:ா)?|உடனே|உடனடியாக|seekiram|udane"
)
TOO_FAR = words(
    r"(?<!delayed )(?<!late )by (?:a|one|1) week|next (?:week|month)|after (?:a|one|1) (?:week|month)|week(?:s)? later|agle (?:hafte|hafta|week|mahine)|ek hafte (?:baad|ke baad)|(?:week|hafte) baad"
    r"|अगले (?:हफ्ते|हफ़्ते|सप्ताह|महीने)|(?:एक )?(?:हफ्ते|हफ़्ते) बाद|அடுத்த (?:வாரம்|மாதம்)|ஒரு வாரம் (?:கழித்து|கழிச்சு)|adutha vaaram"
)

NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12,
    "ek": 1, "teen": 3, "tin": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhe": 6, "che": 6, "chah": 6, "chhah": 6,
    "saat": 7, "sat": 7, "aath": 8, "ath": 8, "nau": 9, "das": 10, "dus": 10, "gyarah": 11, "gyara": 11, "barah": 12, "bara": 12,
    "do": 2,
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पाँच": 5, "पांच": 5, "छह": 6, "छः": 6, "छे": 6, "सात": 7, "आठ": 8, "नौ": 9,
    "दस": 10, "ग्यारह": 11, "बारह": 12,
    "ஒரு": 1, "ஒன்று": 1, "ஒன்னு": 1, "இரண்டு": 2, "ரெண்டு": 2, "இரண்டாவது": 2, "மூன்று": 3, "மூணு": 3, "நான்கு": 4, "நாலு": 4,
    "ஐந்து": 5, "அஞ்சு": 5, "அஞ்சரை": 5, "ஆறரை": 6, "நாலரை": 4, "மூணரை": 3, "பத்தரை": 10, "डेढ़": 1, "ढाई": 2, "dedh": 1, "dhai": 2, "ஆறு": 6, "ஏழு": 7, "எட்டு": 8, "ஒன்பது": 9, "ஒம்பது": 9, "பத்து": 10, "பதினொன்று": 11,
    "பதினொரு": 11, "பதினோரு": 11, "பன்னிரண்டு": 12, "பன்னெண்டு": 12,
    "rendu": 2, "moonu": 3, "naalu": 4, "anju": 5, "aaru": 6, "ezhu": 7, "ettu": 8, "ombadhu": 9, "pathu": 10,
}
_NUM = r"(\d{1,2}|" + "|".join(sorted(map(re.escape, NUMBER_WORDS), key=len, reverse=True)) + r")"
_MIN = r"(?:[:.]\d{2})?"
IN_N_DAYS = [
    re.compile(rf"{L}(?:in|after|within)\s+{_NUM}\s+days?{R}", re.I),
    re.compile(rf"{L}{_NUM}\s+days?\s+(?:later|after|baad|ke baad|time){R}", re.I),
    re.compile(rf"{L}{_NUM}\s+din\s+(?:baad|ke baad|bad|mein|me|ruk\w*){R}", re.I),
    re.compile(rf"{L}{_NUM}\s+दिन\s+(?:बाद|के बाद|में|रुक\S*){R}", re.I),
    re.compile(rf"{L}{_NUM}\s*நாள்\s*(?:கழித்து|கழிச்சு|பிறகு|அப்புறம்|கழிச்சி){R}", re.I),
    re.compile(rf"{L}{_NUM}\s+naal\s+(?:kazhichu|kalichu|apparam|appuram){R}", re.I),
]
CLOCK = re.compile(
    rf"(?P<pre>{L}(?:after|before|by|till|until|around|about|at|from|post|बजे|सुबह|शाम){R}\s*)?"
    rf"{L}{_NUM}{_MIN}\s*(?:(?P<ampm>[ap]\.?\s?m\.?){R}|(?P<unit>o'?\s?clock|baje|bje|bajey|बजे|மணி(?:க்குள்ளே?|க்குள்ள|க்கு\s?மேல்|க்கெல்லாம்|க்கு|ளவில்|யில்|ல)?|mani(?:kku|ku)?){R})?"
    rf"(?P<post>\s*(?:ke baad|ke bad|baad|के बाद|बाद|se pehle|ke pehle|pehle|से पहले|के पहले|पहले|மேல|மேல்|மேலே|பிறகு|அப்புறம்|முன்னாடி|முன்|முன்பு|முன்னால|mela|munnadi|apparam|appuram){R})?",
    re.I,
)
_TO = r"\s*(?:-|–|to|till|se|and|n|से|முதல்|லிருந்து|டு)\s*"
CLOCK_RANGE = re.compile(
    rf"(?P<open>{L}(?:between|btwn|b/w|betw|from){R}\s*)?{L}{_NUM}{_MIN}\s*(?:[ap]m)?{_TO}{_NUM}{_MIN}"
    rf"\s*(?P<unit>[ap]\.?m|baje|बजे|மணி|o'?clock|ke bee?ch|ke darmiyan|के बीच|க்குள்)?", re.I
)
BEFORE = re.compile(r"before|by|till|until|pehle|पहले|முன்|munnadi|க்குள்", re.I)
AFTER = re.compile(r"after|post|baad|bad|बाद|மேல்|மேல|பிறகு|அப்புறம்|mela|app[au]ram", re.I)
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
HINDI_MONTHS = {"जनवरी": 1, "दिसंबर": 12, "दिसम्बर": 12, "ஜனவரி": 1, "டிசம்பர்": 12}
DATES = [
    re.compile(rf"{L}(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:of\s+)?(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*{R}", re.I),
    re.compile(rf"{L}(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+(\d{{1,2}})(?:st|nd|rd|th)?{R}", re.I),
    re.compile(rf"{L}(\d{{1,2}})\s*(जनवरी|दिसंबर|दिसम्बर|ஜனவரி|டிசம்பர்)"),
    re.compile(rf"{L}(\d{{1,2}})/(\d{{1,2}})(?:/\d{{2,4}})?{R}"),  # not "9-10", which is a time window
    re.compile(rf"{L}(\d{{1,2}})\s*(?:tareekh|tarikh|tareek|तारीख|தேதி|aam thethi|ஆம் தேதி|தேதிக்கு)", re.I),
    re.compile(rf"{L}(?:on\s+)?(?:the\s+)?(\d{{1,2}})(?:st|nd|rd|th){R}(?!\s*(?:cross|main|floor|stage|phase|block|street|lane|road|sector|avenue))", re.I),
]

# "not tomorrow" (before) and "kal nahi" (after)
NOT_BEFORE = re.compile(r"(?:\bnot|\bno|\bexcept|\binstead of|\bcan'?t(?: do)?|\bavoid|\bskip|\brather than)\s*(?:on|in|the|this|for|possible|available|free|around|be|at home|home)?\s*(?:on\s+|the\s+)?$", re.I)
UNTIL_BEFORE = re.compile(r"\b(?:till|until|upto|up to)\s*$", re.I)
UNTIL_AFTER = re.compile(r"^\s*(?:night|evening|raat|shaam|रात|शाम)?\s*(?:tak|तक|வரை\S*|varaikum)(?!\S)", re.I)
DELIVER_BY = re.compile(r"^\W*(?:subah|dopahar|shaam|raat|सुबह|दोपहर|शाम|रात|காலை|மதியம்|மாலை)?\s*(?:tak|तक|வரை\S*)?\s*(?:bhej|de\b|do\b|dena|la\b|deliver|pahu|mil|भेज|दे|ला|डिलीवर|पहुँ|पहुं|मिल)", re.I)
LIST_GLUE = re.compile(r"\s*(?:or|and|nor|ya|aur|/|या|और|அல்லது)\s*", re.I)
NOT_AFTER = re.compile(
    r"^\s*(?:ko|ke|mein|me|to|toh|ku|la|को|तो|में|के दिन|is|will|i am|i'm|i|im|main|mai|मैं|நான்|naan)?\s*(?:am|i|main|मैं)?\s*"
    r"(?:(?:to |toh |तो )?(?:meeting|busy|office|kaam|bahar|baahar|बाहर|काम|मीटिंग|ऑफिस|மீட்டிங்|வேலை|வெளிய)|nahi|nhi|nahin|nai|mat|not|won'?t|wont|can'?t|cant|cannot|busy|no\b|out of|नहीं|नही|मत|mushkil|difficult|not possible|मुश्किल|கஷ்டம்|வேண்டாம்|வேணாம்|முடியாது|முடியல|இல்ல|இருக்க மாட்ட|வீட்ல இருக்க மாட்ட|venam|vendam|mudiyathu|illa)",
    re.I,
)
# A past-tense marker cancels the day words before it: "kal ghar pe nahi tha" is yesterday.
PAST = words(
    r"tha|thi|the the|gaya tha|gayi thi|gaye the|hua tha|aaya tha|था|थी|थे|गया|गई|गए|आया|आए|आयी"
    r"|இருந்தேன்|இருந்தோம்|இல்லை?ங்க|போயிருந்தேன்|போயிருந்தோம்|போயிட்டேன்|வந்தப்போ|வந்தாங்க|வந்தீங்க|இருந்துச்சு|வரல|வரலை|வரவில்லை"
    r"|irundhen|irunthen|poirundhen|poiten|varala|varalai"
)
PAST_EN = re.compile(r"\b(?:was|were|wasn'?t|weren'?t|missed|didn'?t|did not|came|had)\b[^,.;]*$", re.I)


BUSY = re.compile(r"\b(?:not|busy|out|away|travel\w*|bahar|nahi)\b|बाहर|नहीं|व्यस्त|बिज़ी|வெளிய|இருக்க மாட்ட", re.I)
NEXT_DAY = re.compile(r"\b(?:uske|us ke) (?:agle|baad wale) din\b|\bthe (?:next day|day after that)\b|उसके (?:अगले|बाद वाले) दिन|அதுக்கு அடுத்த நாள்|அடுத்த நாள்", re.I)


_SPOKEN_DATES = {
    "ikkis": 21, "bais": 22, "baees": 22, "teis": 23, "tees": 30, "chaubis": 24, "chobis": 24, "pachis": 25, "pachees": 25, "chabbis": 26, "sattais": 27,
    "atthais": 28, "untis": 29, "ikattis": 31, "इक्कीस": 21, "बाईस": 22, "बाइस": 22, "तेईस": 23, "तेइस": 23, "चौबीस": 24, "पच्चीस": 25, "छब्बीस": 26,
    "सत्ताईस": 27, "अट्ठाईस": 28, "उनतीस": 29, "तीस": 30, "इकतीस": 31,
}
SPOKEN_DATE = re.compile(rf"{L}({'|'.join(_SPOKEN_DATES)})(?=\s*(?:tareekh|tarikh|tareek|dec|jan|तारीख|दिसं|दिसम्|जनवरी))", re.I)


class DayInfo:
    """What the message said about time. `problem` explains a day we understood but cannot book."""

    def __init__(self):
        self.day = None  # date
        self.slot = None
        self.anytime = False
        self.asap = False
        self.too_far = False
        self.negated_slot = None
        self.outside = ""  # too_late / too_early: they named an hour when we do not deliver

    def __bool__(self):
        return bool(self.day or self.slot or self.anytime or self.asap or self.too_far)


def read(text, today=None, time_asked=False):
    """Find the day and slot the customer wants. Later, un-negated mentions win ("no, evening").
    time_asked: we just asked for a time, so "1 to 3 is best" is one."""
    now = ist_now()
    today = today or now.date()
    info = DayInfo()
    text = re.sub(r"\bgood (?:morning|afternoon|evening|night)\b|\bsuprabhat\b|காலை வணக்கம்|शुभ (?:प्रभात|संध्या)", " ", text, flags=re.I)
    text = re.sub(rf"{L}(?:half past|quarter past|saadhe|sadhe|sava|साढ़े|साढे|सवा)\s+", "at ", text, flags=re.I)
    text = re.sub(rf"{L}(?:quarter to|paune|पौने)\s+", "before ", text, flags=re.I)
    text = SPOKEN_DATE.sub(lambda m: str(_SPOKEN_DATES[m[1].lower()]), text)
    mentions = _day_mentions(text, today)
    kept = [m for m in mentions if not _cancelled(text, m, mentions)]
    if kept:
        info.day = kept[-1][2]
        if len(kept) > 1 and re.search(rf"{L}(?:or|ya|या|அல்லது|illana|இல்லனா|இல்லைனா){R}", text[kept[0][1]:kept[-1][0]], re.I):
            info.day = kept[0][2]  # "tomorrow or day after": take the sooner one and read it back

    elif mentions and NEXT_DAY.search(text):  # "not today or tomorrow, the day after that"
        info.day = mentions[-1][2] + timedelta(days=1)
    following = NEXT_DAY.search(text)
    if kept and following and not _negated(text, *following.span()) and not BUSY.search(text[following.end():]):
        # "busy today and tomorrow. Come the day after that"
        earlier, later = [m for m in mentions if m[1] <= following.start()], [m for m in mentions if m[0] >= following.end()]
        if earlier and not later:
            info.day = earlier[-1][2] + timedelta(days=1)

    slots = _slot_mentions(text)
    dropped_days = [m for m in mentions if m not in kept]
    live = [
        s for s in slots
        if not _negated(text, s[0], s[1])
        # "travelling till wed night": the slot goes with the day it is attached to
        and not (kept and any(0 <= s[0] - m[1] <= 2 for m in dropped_days))
    ]
    if not live:  # words like "shaam" are clearer than numbers, so clock times only count without them
        live = [c for c in _clock_mentions(text, time_asked) if not _negated(text, c[0], c[1])]
    if live:
        info.slot = live[-1][2]
    info.outside = _outside_hours(text)
    if info.outside:
        info.slot = "evening" if info.outside == "too_late" else "morning"
    dead = [s for s in slots if s not in live]
    if dead:
        info.negated_slot = dead[-1][2]
    # "kal subah nahi, shaam ko": the day survives when only the slot was swapped.
    if not info.day and info.slot and dead and mentions:
        cancelled_day = mentions[-1]
        if not _past(text, cancelled_day):
            info.day = cancelled_day[2]
    info.anytime = bool(ANYTIME.search(text))
    info.asap = bool(ASAP.search(text))
    info.too_far = bool(TOO_FAR.search(text)) and not info.day
    return info


def _day_mentions(text, today):
    """[(start, end, date)] in reading order."""
    found, taken = [], [False] * (len(text) + 1)

    def add(match, day):
        if day and not any(taken[match.start():match.end()]):
            found.append((match.start(), match.end(), day))
            taken[match.start():match.end()] = [True] * (match.end() - match.start())

    for i, pattern in enumerate(DATES):
        for m in pattern.finditer(text):
            add(m, _calendar_date(i, m, today))
    for pattern in IN_N_DAYS:
        for m in pattern.finditer(text):
            add(m, today + timedelta(days=_number(m.group(1))))
    for offset, pattern in DAYS:
        for m in pattern.finditer(text):
            add(m, today + timedelta(days=offset))
    for weekday, pattern in enumerate(WEEKDAY_RES):
        for m in pattern.finditer(text):
            add(m, today + timedelta(days=(weekday - today.weekday()) % 7))
    return sorted(found)


def _calendar_date(kind, m, today):
    try:
        if kind == 0:
            day, month = int(m[1]), MONTHS.index(m[2].lower()[:3]) + 1
        elif kind == 1:
            day, month = int(m[2]), MONTHS.index(m[1].lower()[:3]) + 1
        elif kind == 2:
            day, month = int(m[1]), HINDI_MONTHS[m[2]]
        elif kind == 3:
            day, month = int(m[1]), int(m[2])
        else:
            day, month = int(m[1]), today.month
        candidate = date(today.year, month, day)
        if candidate < today:  # "2nd" said on the 30th, or January said in December
            candidate = date(today.year + 1, month, day) if kind < 4 else _next_month(today, day)
        return candidate
    except ValueError:
        return None


def _next_month(today, day):
    first = (today.replace(day=1) + timedelta(days=32)).replace(day=1)
    return first.replace(day=day)


def _number(token):
    return int(token) if token.isdigit() else NUMBER_WORDS.get(token.lower(), 0)


def _slot_mentions(text):
    return sorted((m.start(), m.end(), slot) for slot, pattern in SLOT_WORDS.items() for m in pattern.finditer(text))


def _clock_mentions(text, time_asked=False):
    window = _slot_from_range(text, time_asked)
    if window:
        return [window]
    found = []
    for m in CLOCK.finditer(text):
        slot = _slot_from_clock(m)
        if slot:
            found.append((m.start(), m.end(), slot))
    return sorted(found)


def _slot_from_range(text, time_asked=False):
    """"10-12 baje", "4 to 6 pm": the start of the window decides."""
    m = next((m for m in CLOCK_RANGE.finditer(text) if m["open"] or m["unit"] or (time_asked and max(_number(m[2]), _number(m[3])) <= 12)), None)
    start, end = (_number(m[2]), _number(m[3])) if m else (0, 0)
    if not (1 <= start <= 23 and 1 <= end <= 23):
        return None
    if start < 8 or ((m["unit"] or "").lower().startswith("p") and start < end):
        start += 12 if start < 12 else 0
    return m.start(), m.end(), "morning" if start < 12 else "afternoon" if start < 16 else "evening"


def _slot_from_clock(m):
    pre, post, unit, ampm = m["pre"] or "", m["post"] or "", m["unit"] or "", m["ampm"] or ""
    before, after = bool(BEFORE.search(pre + post + unit)), bool(AFTER.search(pre + post))
    if not (ampm or unit or before or after or re.match(r"at\b", pre, re.I)):
        return None  # a bare number is a house number, not a time
    if not (ampm or unit or pre or m.group(2).isdigit()):
        return None  # "call kar do baad mein": here "do" is not two o'clock
    if not (ampm or unit) and re.match(r"\s*(?:days?|din|दिन|நாள்|minutes?|mins?|hours?|%|percent|rs|rupees)", m.string[m.end():], re.I):
        return None
    hour = _number(m.group(2))
    if not 1 <= hour <= 23:
        return None
    if ampm.lower().startswith("p") and hour < 12:
        hour += 12
    elif not ampm and hour < 8:
        hour += 12  # couriers do not deliver at 6 in the morning
    if before:
        hour -= 1
    if hour < 12:
        return "afternoon" if after and hour >= 11 else "morning"
    return "afternoon" if hour < 16 else "evening"


_NIGHT = words(r"night|nite|tonight|raat|रात|இரவு|ராத்திரி|நைட்|rathiri|midnight")
_NOT_A_WISH = re.compile(  # "he came at 9 pm yesterday", "not after 9 pm", "I reach home at 9 pm"
    r"\b(?:yesterday|called|came|was|were|did|didn'?t|not|don'?t|never|nahi|mat|tha|thi|aaya|busy|reach\w*|sleep\w*|working|office)\b|नहीं|मत|था|थी|आया|வேண்டாம்|வேணாம்|வந்த|இல்ல", re.I)
_UNTIL = re.compile(r"^\s*(?:tak|तक|வரை\S*)(?!\S)", re.I)


def _outside_hours(text):
    """The slots run from 9 to 8. "9 pm" is still read as evening, but we have to say it is not possible."""
    window = next((m for m in CLOCK_RANGE.finditer(text) if m["open"] or m["unit"]), None)
    if window:
        start, unit = _number(window[2]), (window["unit"] or "").lower()
        if _NOT_A_WISH.search(_clause(text, window)):
            return ""
        night = unit.startswith("p") or _near(_NIGHT, text, window)
        return "too_late" if night and 8 <= start < 12 and start < _number(window[3]) else ""
    for m in CLOCK.finditer(text):
        pre, post, unit, ampm = m["pre"] or "", m["post"] or "", m["unit"] or "", (m["ampm"] or "").lower()
        night = _near(_NIGHT, text, m)
        hour = _number(m[2])
        if not (ampm or unit or (night and m[2].isdigit())) or not 1 <= hour <= 23:
            continue
        if _NOT_A_WISH.search(_clause(text, m)):
            continue
        before = BEFORE.search(pre + post + unit) or _UNTIL.match(text[m.end():])
        after = AFTER.search(pre + post) or "மேல்" in unit
        if ampm.startswith("p") or (night and not ampm and 7 <= hour < 12):
            hour += 12 if hour < 12 else 0
        elif hour == 12 and (night or ampm.startswith("a")):
            hour = 24
        elif not ampm and hour < 8:
            continue  # "7 baje" is the evening
        past_the_hour = bool(re.search(r"[:.](?!00)\d\d", m[0]))
        if not before and (hour > 20 or hour == 20 and (after or past_the_hour)):
            return "too_late"
        if ampm.startswith("a") and not after and (hour < 9 or hour == 9 and before):
            return "too_early"
    return ""


def _clause(text, m):
    """"I am not home, come at 9 pm": the "not" belongs to the other half."""
    end = r"[,;!?।\n]|\.\s"
    return re.split(end, text[:m.start()])[-1] + m[0] + re.split(end, text[m.end():])[0]


def _near(pattern, text, m):
    return bool(pattern.search(text[max(0, m.start() - 12):m.end() + 14]))


def _past(text, mention):
    start, end, _ = mention
    clause_end = re.search(r"[,.;!?।\n]", text[end:])
    tail = text[end : end + clause_end.start() if clause_end else len(text)]
    marker = PAST.search(tail)
    if marker:
        # only cancels if no other day or slot word sits between, e.g. "kal ghar pe nahi tha parso aana"
        between = tail[: marker.start()]
        return not any(p.search(between) for _, p in DAYS)
    return False


def _cancelled(text, mention, mentions):
    start, end, day = mention
    if _past(text, mention):
        return True
    if day == ist_now().date() and PAST_EN.search(text[:start]) and len(mentions) == 1 and re.search(r"today", text[start:end], re.I):
        return not re.search(r"\b(?:but|so|please|deliver|send|come)\b", text[:start], re.I)
    if _negated(text, start, end):
        return True
    # "Wednesday tak bahar hoon" rules the day out, "kal tak bhej do" asks for it
    if (UNTIL_BEFORE.search(text[:start]) or UNTIL_AFTER.match(text[end:])) and not DELIVER_BY.search(text[end:]):
        return True
    # "aaj aur kal nahi": so does a "nahi" at its end
    following = [m for m in mentions if m[0] >= end]
    if following and LIST_GLUE.fullmatch(text[end:following[0][0]]) and NOT_AFTER.match(text[following[0][1]:]):
        return True
    # "not free tue or wed": the "not" covers the whole list
    previous = [m for m in mentions if m[1] <= start]
    return bool(previous) and bool(LIST_GLUE.fullmatch(text[previous[-1][1]:start])) and bool(NOT_BEFORE.search(text[:previous[-1][0]]))


def _negated(text, start, end):
    return bool(NOT_BEFORE.search(text[:start]) or NOT_AFTER.match(text[end:]))


# --- booking rules ---


def earliest_open_slot(day, now=None):
    now = now or ist_now()
    if day != now.date():
        return "morning"
    return next((s for s in SLOTS if now.hour < SLOT_CLOSES[s]), None)


def problem_with(day, slot=None):
    """None if bookable, else past / sunday / too_far / slot_passed."""
    now = ist_now()
    if day < now.date():
        return "past"
    if day > now.date() + timedelta(days=MAX_DAYS):
        return "too_far"
    if day.weekday() == 6:
        return "sunday"
    if day == now.date() and (earliest_open_slot(day, now) is None or (slot and now.hour >= SLOT_CLOSES[slot])):
        return "slot_passed"
    return None


def open_days():
    today = ist_now().date()
    days = [today + timedelta(days=n) for n in range(MAX_DAYS + 1)]
    return [d for d in days if not problem_with(d)]


def nearest_open_day(day, slot=None):
    """The closest day we can offer instead: the next one if there is one, else the latest before it."""
    options = [d for d in open_days() if not problem_with(d, slot)]
    later = [d for d in options if d > day]
    return later[0] if later else options[-1]


def as_date(value):
    return datetime.strptime(value, "%Y-%m-%d").date() if isinstance(value, str) else value
