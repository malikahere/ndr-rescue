"""Is this message really a yes to the plan we just read back?

A wrong "yes" books a courier or sends a parcel back; a missed "yes" costs one more question. So the
test is strict: a yes-word must be there, nothing negative, no question, no "let me check first", and
almost nothing left over that we cannot explain.
"""
import re

from . import schedule


YES, NO, BUT, UNCLEAR = "yes", "no", "but", "unclear"

# "no problem" and friends contain a no-word but agree
_HARMLESS = re.compile(
    r"\b(?:der|late|bhool\w*|bhul\w*|badal\w*|chinta|tension) (?:mat|na|nahi)(?: kar\w*| hona)?\b|\bmat (?:bhool\w*|bhul\w*)\b|\bdon'?t (?:be late|forget|delay|change it|worry)\b|(?:देर|लेट|भूलना|भूलिए\S*|भूलिएगा|बदलना|चिंता) (?:मत|न|नहीं)(?: कर\S*)?|(?:மறக்க|லேட்|தாமத)\S*\s*(?:பண்ண)?ாதீங்க|மறந்துடாதீங்க|"
    r"\bno (?:problems?|issues?|worries|prob)\b|\bkoi (?:baat|dikkat|problem|issue) nahi\b|कोई (?:बात|दिक्कत|परेशानी|समस्या) नहीं|பரவாயில்ல\S*|பிரச்சனை இல்ல\S*|\bparavai?lla\b", re.I)
_HOLD = re.compile(
    r"\b(?:let me|wait|hold on|later|not sure|maybe|might|think|thinking|see|ask(?! (?:him|them|the|courier|delivery))|asking|check with|confirm with|will confirm|get back|one (?:min|minute|sec)|first)\b"
    r"|\b(?:ruko|rukiye|rukna|soch\w*|puch\w*|pooch\w*|ek (?:min|minute)|baad mein bata\w*|shayad|dekh(?:ta|ti|te) h\w*|bata(?:ta|ti|unga|ungi) h?\w*|pehle)\b"
    r"|रुक(?:ो|िए|िये)|सोच|पूछ|एक मिनट|बाद में बता|शायद|बताता|बताती|बताऊँगा|बताऊंगा|देखता|देखती|யோசி|கேட்டு|கேக்க|அப்புறம் சொல்|பிறகு சொல்|பாத்துட்டு|இருங்க|\b(?:yosich\w*|kettu|aprom solr\w*)\b", re.I)
_QUESTION = re.compile(
    r"\?|^\W*(?:is|are|can|could|will|would|what|when|who|how|why|which|where|do|does|did|should|kya|kyu\w*|kaun\w*|kab|kaise|kahan|kitn\w*|क्या|कब|कौन|कैसे|कहाँ|कहां|कितन\S*|क्यों|என்ன|எப்ப\S*|யார\S*|எவ்வளவு|ஏன்)(?=\s)"
    r"|\s(?:kya|क्या|na kya)\s*$", re.I)
_NEGATIVE = re.compile(
    r"\b(?:no|nope|nah|naa?|not|never|don'?t|do not|didn'?t|doesn'?t|can'?t|cannot|won'?t|isn'?t|wrong|incorrect|cancel|nahi|mat|galat|rehne d\w*|mana|illa\w*|venam|vendam|venda|thappu|mudiyathu)\b"
    r"|नहीं|नही|गलत|ग़लत|(?<!\S)(?:मत|न|ना)(?!\S)|रहने द|निरस्त|इल्ला|இல்ல|வேண்டாம்|வேணாம்|தவறு|தப்பு|முடியாது|வராது|படாது|கூடாது|சரியில்ல", re.I)
_CHANGE = re.compile(
    r"\b(?:change|changed|edit|update|correct (?:the|my|it)|badal\w*|instead|replace|half|less|extra|office|shop|another|other|different|doosr\w*|dusr\w*)\b|बदल|ठीक कर|की जगह|आगे कर|ऑफिस|दुकान|दूसर|ஆபீஸ்|வேற|வேறு|आधा|कम कर|மாத்த|மாத்து|மாற்ற|மாற்று|\b(?:maath?u\w*|matth?unga)\b", re.I)
_PART_OF_ADDRESS = re.compile(r"\b(?:pin\w*|landmark|number|no|flat|house|street|gali|name|floor|tower)\b|पिन|लैंडमार्क|नंबर|गली|फ्लैट|பின்\S*|லேண்ட்\S*|அடையாளம்|நம்பர்|எண்|தெரு", re.I)
_CONDITION = re.compile(
    r"\b(?:but|only|except|however|just|lekin|magar|sirf|bas|par(?=\s+(?!bhej|de\b|aa))|unless|if|agar)\b|लेकिन|मगर|सिर्फ|सिर्फ़|(?<!\S)(?:बस|अगर)(?!\S)|(?:^|[,।]|है|हाँ|हां|जी|ठीक|सही)\s*पर(?!\S)|ஆனா(?:ல்)?|மட்டும்|\baana\b(?=\s+\S+\s+\S+)", re.I)

_AGREE = re.compile(
    r"👍|👌|✅|✔|🆗|💯|\b(?:yes+|yeah|yea|yep|yup|yus|ya+|y|ok+a*y*|okey|oky|k+|sure|correct|crct|crr?ct|right|perfect|fine|done|confirm(?:ed)?|absolutely|exactly|agreed|go ahead|proceed|great|cool|good|works|alright|book(?: it)?|do it|all good|looks good|sounds good|that'?s it|definitely|of course)\b"
    r"|\b(?:ha+n*|hn+|hm+|han+ji|haanji|ji+|jee|the*k|thik|theak|tik|teek|sahi|shi|bilkul|pakka|zaroor|jarur|zarur|chalega|chalegi|manzoor|badhiya|a+c+h+a|ek ?dum|wahi)\b"
    r"|हाँ|हां|(?<!\S)(?:हा|हम्म|हूँ)(?!\S)|जी|ठीक|सही|करेक्ट|बिल्कुल|बिलकुल|ओके|ओक|पक्का|ज़रूर|जरूर|चलेगा|कन्फर्म|कंफर्म|मंजूर|मंज़ूर|हो जाएगा|अच्छा|यस|डन|वही|इसी|यही"
    r"|ஆம்|ஆமா\S*|சரி(?!யில்ல)\S*|ஓகே\S*|ஓக்கே|கண்டிப்பா\S*|கன்ஃபார்ம்|கன்பார்ம்|கரெக்ட\S*|யெஸ்|எஸ்|நல்லது|டன்|உறுதி\S*|(?<!\S)ம்+(?!\S)|அதே ?தான்|அதேதான்|அதான்|அதுதான்"
    r"|\b(?:a+ma+(?:m|nga|mnga)?|s[ae]ri(?:nga|ngala|pa|da|anna)?|kandippa)\b", re.I)
# Verbs that repeat the request itself, so they neither add nor contradict anything
_REPEATS_PLAN = {
    "reattempt": r"\b(?:deliver(?:y|ed)?|send|bring|come|bhej\w*|la(?:o|na|iye)|aa(?:o|na|iye|jao|iyega)?|de(?:na|do|dena)?|book\w*)\b|भेज\S*|आ(?:इए|ओ|ना|इएगा)|डिलीवर\S*|लाइए|அனுப்பு\S*|வாங்க|வாருங்கள்|வரலாம்|வரட்டும்|\b(?:va+nga|anup+u\w*)\b",
    "address": r"\b(?:address|addres|pata|location|deliver|send|bhej\w*|save|update)\b|पता|एड्रेस|முகவரி|அட்ரஸ்|அனுப்பு\S*",
    "prepaid": r"\b(?:online|upi|link|pay(?:ment)?|send|bhej\w*|share|prepaid|gpay|phonepe|paytm|card|change|badal|switch|convert)\b|ऑनलाइन|लिंक|भेज\S*|भुगतान|पेमेंट|यूपीआई|ஆன்லைன்\S*|லிங்க்\S*|அனுப்பு\S*|பே|பண்ணு\S*|பண்ற\S*|பண்றேன்|மாத்து\S*|மாற்று\S*|பணம்|\b(?:anup+u\w*|maathunga)\b",
    "rto": r"\b(?:return\w*|send|take|back|cancel\w*|wapas|le ?ja\w*|lejao|bhej\w*|raddh?|order|parcel|it)\b|वापस|वापिस|रिटर्न|कैंसल|कैंसिल|रद्द|निरस्त|भेज\S*|ले जा\S*|लौटा\S*|திருப்பி|ரிட்டர்ன்|ரத்து|கேன்சல்|அனுப்பு\S*|எடுத்து\S*|\b(?:thirup+i|anup+u\w*|edunga)\b",
}
# What is left of a day or time that merely repeats the plan
_TIMES = [*schedule.DATES, schedule.CLOCK_RANGE, schedule.CLOCK, *(p for _, p in schedule.DAYS), *schedule.WEEKDAY_RES, *schedule.SLOT_WORDS.values()]
_FILLER = re.compile(
    r"\b(?:it|its|it's|is|that|this|the|a|for|me|my|i|am|are|you|please|pls|plz|sir|madam|mam|maam|bro|dear|and|so|then|now|to|on|in|at|be|will|with|time|day|slot|also|very|too|thanks?|thank|thankyou|ty|kindly|same|all|yours?|there|home|available|we|us|can|do|have"
    r"|hai+|he|h|hain|ho|hoga|to|toh|bhai|bhaiya|bhaisahab|ye|yeh|wo|woh|hi|ko|ka|ki|ke|se|mein|main|mai|mujhe|kar|karo|kardo|karna|kijiye|dijiye|dijiyega|do|de|dena|diya|rahega|raha|yahi|bhi|jaldi|sab|kuch|shukriya|dhanyavaa?d|ghar|pe|par|rahunga|rahungi|h?u|hu|hoon"
    r"|nga|pa|da|dhan|thaan|iru[kc]?ku|nandri|anna)\b"
    r"|(?<!\S)(?:है|हैं|हे|हो|होगा|तो|ये|यह|वो|ही|को|का|की|के|से|में|मैं|मुझे|भैया|भाई|साहब|सर|कर|करो|करें|दो|दीजिए|दीजिये|कीजिए|कीजिये|दीजिएगा|दें|रहेगा|यही|भी|जल्दी|सब|धन्यवाद|शुक्रिया|अब|बात|पर|घर|तब|फिर)(?!\S)"
    r"|(?<!\S)(?:இருக்கு\S*|தான்|அது|இது|இப்போ|இப்ப|ங்க|சார்|அண்ணா|பண்ணு\S*|பண்ணிடு\S*|செய்யு\S*|செய்கிறேன்|போடு\S*|போட்டுடு\S*|நன்றி\S*|தேங்க்ஸ்\S*|எல்லாம்|அப்படியே|கொள்ளுங்கள்|ப்ளீஸ்|மேடம்|பண்றேன்|நான்|எனக்கு|நேரம்)(?!\S)|🙏|🙂|😊", re.I)


def _strip(text, *patterns):
    for pattern in patterns:
        text = pattern.sub(" ", text)
    return text


def read(text, goal, refusal=(), same_plan=False, has_note=False):
    """yes / no / but (agrees with a condition) / unclear. `text` is already normalised.
    `refusal` are the patterns that say "I do not want it": on the return question they mean yes.
    has_note: "but call me first" was already taken out as a note for the courier.
    same_plan: they repeated the plan's own day or address, which counts as agreeing to it."""
    text = _strip(text, _HARMLESS)
    if _HOLD.search(text) or _QUESTION.search(text):
        return UNCLEAR
    agrees = bool(_AGREE.search(text))
    if goal == "rto":
        bare = _strip(text, *refusal, re.compile(r"\bcancel\w*|निरस्त\S*|कैंस\S*", re.I))
        if bare != text:  # "no, I don't want it" agrees with a return
            agrees, text = True, re.sub(rf"^\W*(?:{_JUST_NO.pattern})", " ", bare, flags=re.I)
    repeats = re.compile(_REPEATS_PLAN[goal], re.I)
    explained = _strip(text, repeats)
    first_yes, negative = _AGREE.search(explained), _NEGATIVE.search(explained)
    if negative:  # "yes, give it to the guard if I am not there" is not a no; "sahi nahi hai" is
        leads = first_yes and first_yes.start() < negative.start() and len(explained[first_yes.end() : negative.start()].split()) >= 1
        return UNCLEAR if leads else NO
    if goal == "address" and not _PART_OF_ADDRESS.search(text):
        explained = _strip(explained, _CHANGE)  # "ok, change it" is about this very plan
    if goal != "prepaid" and _CHANGE.search(explained):
        return NO
    if not agrees and explained == text and not same_plan:  # "bhej do" alone agrees too
        return UNCLEAR
    left = _strip(explained, _AGREE, *(_TIMES if same_plan else ()))
    conditional = _CONDITION.search(explained)
    left = _strip(left, _FILLER)
    if re.search(r"\d", left):
        return UNCLEAR  # a number we cannot place may be a correction
    if conditional:
        more = len(re.findall(r"[^\s\W_][^\s,.!।]*", _strip(left, _CONDITION)))
        return BUT if more > (1 if has_note else 0) or (not has_note and re.search(r"\b(?:but|lekin|magar)\W*$", left, re.I)) else YES
    # "yes, my brother will be there": more words are fine after a leading yes, but not a whole story
    return YES if len(re.findall(r"[^\s\W_][^\s,.!।]*", left)) <= (3 if leads_with_yes(text) else 1) else UNCLEAR


_JUST_NO = re.compile(
    r"\b(?:no+|nope|nah|naa?h?|nahi|not (?:now|needed|required)|illa\w*|venam|vendam)\b|नहीं|नही|இல்ல\S*|வேண்டாம்|வேணாம்", re.I)


def is_bare_no(text):
    """The whole message is "no", give or take politeness. "Phone nahi utha paya" is not."""
    return bool(_JUST_NO.search(text)) and not re.search(r"[^\W_]", _strip(text, _JUST_NO, _FILLER))


def is_bare_yes(text):
    return bool(_AGREE.search(text)) and not re.search(r"[^\W_]", _strip(text, _AGREE, _FILLER))


def is_waiting(text):
    """"Let me check with my husband": neither yes nor no, and not a misunderstanding either."""
    return bool(_HOLD.search(text)) and not _QUESTION.search(text)


def leads_with_yes(text):
    match = _AGREE.search(text)
    return bool(match) and not re.search(r"[^\W_]", text[: match.start()])


def asks_for_change(text):
    return bool(_CHANGE.search(text))


def is_question(text):
    return bool(_QUESTION.search(text))


