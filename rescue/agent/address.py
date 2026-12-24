"""Pull house/street, landmark and pincode out of a chat message.

Runs only on our server. Address text is never sent to an LLM (see brain.needs_llm).
"""
import re

from . import schedule
from .schedule import L, R, words

CITIES = {
    "560": "Bengaluru", "400": "Mumbai", "110": "Delhi", "226": "Lucknow", "500": "Hyderabad",
    "600": "Chennai", "641": "Coimbatore", "411": "Pune", "302": "Jaipur", "800": "Patna",
}
CITY_WORDS = words(
    r"(?:new )?delhi|mumbai|bombay|bengaluru|bangalore|lucknow|hyderabad|chennai|madras|coimbatore|kovai|pune|jaipur|patna"
    r"|नई दिल्ली|दिल्ली|मुंबई|मुम्बई|बम्बई|बेंगलुरु|बेंगलूरु|बंगलुरु|बैंगलोर|बंगलौर|लखनऊ|कोयंबटूर|कोयम्बटूर|हैदराबाद|चेन्नई|पुणे|जयपुर|पटना|சென்னை|கோயம்புத்தூர்|கோயமுத்தூர்|கோவை|ஹைதராபாத்|ஐதராபாத்|மும்பை|பெங்களூர்|பெங்களூரு|பெங்களுரு|புனே|புணே|டெல்லி|தில்லி|புது தில்லி|லக்னோ|ஜெய்ப்பூர்|பாட்னா"
    r"|u\.?p\.?|uttar pradesh|bihar|rajasthan|maharashtra|karnataka|tamil ?nadu|telangana|उत्तर प्रदेश|बिहार|राजस्थान|தமிழ்நாடு"
)
_DIGITS = str.maketrans("०१२३४५६७८९௦௧௨௩௪௫௬௭௮௯", "01234567890123456789")

PLACE_NOUN = words(
    r"flat|house|h\.? ?no|hno|room|kholi|haveli|veedu|theru|door|d\.? ?no|plot|apartments?|appartments?|apts?|aptt?|society|soc|sector|sec|nagar|colony|road|rd|street|st|lane|gali|galli"
    r"|cross|main (?:road|rd|street|cross)|\d+(?:st|nd|rd|th) main|block|blk|phase|floor|flr|tower|wing|layout|vihar|puram|enclave|extension|extn|ext|stage|marg|chowk|mohalla|bagh|ganj|gunj"
    r"|villa|residency|heights|park|garden|gardens|chawl|building|bldg|bhavan|bhawan|niwas|kunj|makaan|makan|quarters?|qtr|avenue|ave|circle"
    r"|कमरा|चॉल|हवेली|कोठी|मकान|फ्लैट|फ़्लैट|घर नंबर|घर नं|प्लॉट|गली|रोड|सड़क|नगर|कॉलोनी|कालोनी|सेक्टर|मोहल्ला|मुहल्ला|अपार्टमेंट|ब्लॉक|मार्ग|चौक|विहार|बाग|गंज|मंज़िल|मंजिल|टावर|सोसाइटी|सोसायटी|एन्क्लेव|पुरम|बिल्डिंग|लेन|हाउस"
    r"|வீட்டு எண்|வீடு எண்|கதவு எண்|எண்|பிளாட்|ஃபிளாட்|ப்ளாட்|தெரு|தெருவில்|நகர்|சாலை|ரோடு|காலனி|அபார்ட்மெண்ட்ஸ்?|குறுக்கு|மாடி|பிளாக்|டவர்|அவென்யூ|லேன்|புரம்|ஹைட்ஸ்|ரெசிடென்சி|விஹார்|கிராஸ்|ஸ்ட்ரீட்|லேஅவுட்|தெரு,"
)
WRONG_ADDRESS = re.compile(
    r"(?:address|addres|adress|addrs|pata|house (?:no|number)|pin ?code|पता|पते|மகவரி|முகவரி|அட்ரஸ்|adrs)[^.;।]{0,25}?"
    r"(?:wrong|incorrect|incomplete|not correct|change|changed|update|missing|galat|badal|adhura|गलत|ग़लत|बदल|अधूरा|தவறு|தப்பு|மாற்ற|மாறி|thappu|thavaru|maathanum)"
    r"|(?:wrong|incorrect|incomplete|change|update|new|galat|naya|गलत|ग़लत|नया|தப்பான|தவறான|புது|pudhu)[^.;।]{0,15}?(?:address|addres|adress|pata|पता|முகவரி|அட்ரஸ்)"
    r"|(?:house|flat|door|plot|street|gali|makaan|ghar)\s*(?:ka |ki )?(?:no|number|num|nambar|name)\b[^.;]{0,25}?(?:missing|forgot|bhool|reh ga|chhu?oo?t|nahi likh|wrong|galat|podala|maranth)"
    r"|(?:டோர்|வீட்டு|கதவு|பிளாட்|தெரு)\s*(?:நம்பர்|எண்|பேர்|பெயர்)[^.]{0,25}?(?:மறந்து|விட்டு|இல்ல|தப்ப|தவற|போடல|மிஸ்)|(?:मकान|फ्लैट|घर|गली)\s*(?:का )?(?:नंबर|नम्बर|नाम)[^।]{0,25}?(?:भूल|छूट|नहीं|गलत|रह)"
    r"|\bshifted\b|\bold address\b|puran[ae] (?:address|pata)|पुराना पता|\bmoved to\b|shift ho g|शिफ्ट हो|வீடு மாறி",
    re.I,
)
ADDRESS_IS_FINE = re.compile(
    r"address (?:is |was )?(?:absolutely |perfectly )?(?:correct|right|fine|ok|same)|same address|address (?:bilkul )?(?:sahi|theek|thik|wahi)|address (?:to |toh )?(?:bilkul )?(?:sahi|theek|wahi)|wahi address|usi (?:address|pate)"
    r"|पता (?:बिल्कुल |तो )?(?:सही|ठीक|वही)|उसी पते|முகவரி சரி|அட்ரஸ் சரி|அதே (?:முகவரி|அட்ரஸ்)|address sari|adhe address",
    re.I,
)

_PIN_LABEL = r"(?:pin\s?-?\s?code|pincode|pin|postal code|zip(?: ?code)?|पिन\s?कोड|पिनकोड|पिन|பின்\s?கோடு|பின்கோடு|பின்|பின்கோட்)"
_LABEL_GLUE = r"(?:\s*(?:no|number|is|hai|to|toh|है|நம்பர்|:|-|=|\.|,))*\s*"
PIN_LABELLED = re.compile(rf"{_PIN_LABEL}{_LABEL_GLUE}(\d[\d ]{{2,8}}\d)(?!\d)", re.I)
PIN_ANY = re.compile(r"(?<![\d-])([1-9]\d{2}\s?\d{3})(?![\d-]|\s?\d)")
PIN_WRONG_LENGTH = re.compile(r"(?<![\w-])(\d{5}|\d{7,8})(?![\w-])")

# "near X" and friends come before the place; "X ke paas" and friends come after it.
_BEFORE = (
    r"(?:(?:nearest |nearby |near by )?land\s?mark|लैंडमार्क|लैंड मार्क|லேண்ட்\s?மார்க்|லேண்டுமார்க்|அடையாளம்)(?:\s*(?:is|hai|h|:|-|है|to|=|में|का नाम|सिर्फ़?|केवल|mein|me|ka naam|sirf|only|bas|மட்டும்))*\s*(?:near(?: to| by)?|opp\.?(?:osite)?|behind)?"
    r"|(?:right |just |exactly )?(?:near(?:\s?by)?(?: to)?|opp(?:osite)?\.?(?: to)?|behind|beside|besides|next to|in front of|adjacent to|close to|across from|above|nr\.?|b/h)"
)
# "paas mein X hai", "பக்கத்துல X இருக்கு"
LANDMARK_THERE_IS = re.compile(
    rf"{L}(?:(?:ghar ke )?(?:paas|pas|samne|saamne|peeche|bagal) (?:mein|me|hi)?|(?:घर के )?(?:पास|सामने|पीछे|बगल) (?:में|ही)|பக்கத்துல|பக்கத்தில்|அருகில்|எதிர்ல|எதிரில்|pakkathula|edhirla)"
    rf"\s+([^,.;।\n]+?)\s+(?:hai|h|है|இருக்கு|இருக்கிறது|உள்ளது|iruku|irukku){R}", re.I)
LANDMARK_BEFORE = re.compile(rf"{L}(?:{_BEFORE}){R}\s*(?:the\s+)?([^,.;।\n]+)", re.I)
_AFTER = (
    r"(?:ke|k|kay)\s+(?:bilkul\s+|theek\s+|thik\s+)?(?:paas|pas|pass|samne|saamne|same|peeche|piche|pichhe|bagal|bagal mein|nazdeek|najdeek|nazdik|najdik|baju|baaju|side|upar|opposite|near|just)(?:\s+(?:mein|me|wali|wala|hai|h))*"
    r"|(?:के|की)\s+(?:बिल्कुल\s+|ठीक\s+|एकदम\s+)?(?:पास|सामने|पीछे|बगल|नज़दीक|नजदीक|करीब|क़रीब|ऊपर|साइड|बाजू)(?:\s+(?:में|वाली|वाला|ही|है))*"
    r"|से\s+(?:सटा|सटी|लगा|लगी)(?:\s+हुआ|\s+हुई)?"
)
LANDMARK_AFTER = re.compile(rf"([^,.;।\n]+?)\s+(?:{_AFTER}){R}", re.I)
_AFTER_TA = (
    r"(?:அருகில்|அருகிலேயே|அருகே|அருகாமையில்|பக்கத்தில்|பக்கத்துல|பக்கத்திலேயே|பக்கம்|கிட்ட|கிட்டே|எதிரில்|எதிரே|எதிர்ல|எதிர்|எதிர்புறம்|பின்னால்|பின்னாடி|பின்புறம்|முன்னால்|முன்|முன்னாடி|மேல)(?:ன்னு|னு)?"
    r"|(?:pakkathula|pakkathil|pakkam|pakathula|pakkathla|kitta|kitte|edhirla|edhire|ethirla|ethiril|ethire|arugil|pinnadi|munnadi)"
)
LANDMARK_AFTER_TA = re.compile(rf"([^,.;।\n]+?)(?:-?க்கு|-?க்குப்|-?க்கே|கிட்ட|\s*ku|\s*kku)?\s+(?:{_AFTER_TA}){R}", re.I)

# Chatter around an address. Removed wherever it leads or trails a piece of it.
_NOISE = [
    r"(?:one sec(?:ond)?|one min(?:ute)?|just a (?:sec|second|minute)|wait|hold on|ruk(?:o|iye|iya)|ek (?:min|minute|second|sec)|thehr\w*|likh(?:o|iye|na)?|p(?:oo|u)ra (?:ye|yeh)|but|lekin|sorry|oh|actually|arre|are|bhai|bhaiya|sir|madam|please|pls|plz|kindly|ok|okay|yes|haan|han|ji|no(?!\s*[.:#-]?\s*\d)|nahi|hello|hi)\b",
    r"(?:the |my |mera |hamara |our |full |correct |complete |new |naya |sahi |right |poora |pura |actual |proper |current |delivery |home |ghar ka |updated )*(?:address|addres|adress|addrs|addr|pata)\b(?:\s*(?:is|was|hai|h|yeh hai|ye hai|to|toh|should be|:|-|=))*",
    r"(?:the )?new one(?:\s+is)?\b",
    r"(?:it is|it's|its|this is|here is|here's|that is|write|note|note down|take|likho|likh lo|note karo|note kar lo|yeh hai|ye hai|ye|yeh|use this|change (?:it )?to|update (?:it )?to|make it|should be|and|aur|or|i am at|i'm at|i live (?:at|in)|i stay (?:at|in)|we live (?:at|in)|moved to|shifted to|staying (?:at|in)|living (?:at|in)|change (?:the |my )?(?:delivery )?address to|deliver (?:it )?(?:to|at)|send (?:it )?(?:to|at)|come to|at|with)\b",
    r"(?:is |was |are )?(?:wrong|incorrect|incomplete|missing|galat|not correct|not complete)\b(?:\s*(?:hai|h|tha|thi|there|in it))*",
    r"(?:house|flat|door) (?:no\.?|number) (?:is |was )?(?:missing|wrong|not there)\b",
    r"(?:ghar|makaan|makan|house) (?:ka |ki )?(?:number|no\.?|nambar)\s*(?:missing|galat|chhoot|choot|chhut|reh|nahi)[\w\s]*?(?:tha|thi|hai|gaya)\b",
    r"(?:मेरा |हमारा |पूरा |सही |नया |घर का )*(?:पता|एड्रेस|अड्रेस|ऐड्रेस)(?:\s*(?:गलत|ग़लत|अधूरा|बदल गया|यह|ये|है|हैं|था|लिखिए|लिखो|नोट कीजिए|नोट करें|नोट करो|:|-))*",
    r"(?:रुको|रुकिए|एक मिनट|एक सेकंड|पूरा यह|पूरा ये|सॉरी|माफ़ कीजिए|माफ कीजिए|जी|हाँ|हां|भैया|नहीं|और|यह है|ये है|लिखिए|लिख लीजिए|नोट कर लीजिए|नोट कीजिए)(?=\s|$)",
    r"(?:मकान|घर|फ्लैट) (?:का )?(?:नंबर|नम्बर) (?:छूट|नहीं|गलत|रह)[^,।]*?(?:गया था|था|है|गया)",
    r"(?:என்|எங்க|எங்கள்|என்னோட|சரியான|முழு|புது|புதிய|வீட்டு|டெலிவரி)*\s*(?:முகவரி|அட்ரஸ்|அட்ரெஸ்)(?:\s*(?:தவறு|தப்பு|தவறாக உள்ளது|தப்பா இருக்கு|மாறிடுச்சு|மாறிவிட்டது|இது|இதுதான்|இதோ|:|-))*",
    r"(?:மன்னிக்கவும்|சாரி|ஆமா|ஆம்|சரி|இல்ல|இல்லை|இது தான்|இதுதான்|மற்றும்|அப்புறம்|சரியானது|குறிச்சுக்கோங்க)(?=[\s,]|$)",
    r"(?:en|enga|ennoda|correct|full|pudhu)\s+address(?:\s*(?:thappu|thappa iruku|idhu|ithu|idhu dhan|:|-))*",
]
NOISE_START = re.compile(rf"^(?:\s*(?:{'|'.join(_NOISE)})[\s:,\-–=]*)+", re.I)
NOISE_END = re.compile(
    r"[\s,:\-–=]+(?:\b(?:hai|h|hain|is my address|is the address|is correct|is the correct (?:address|one)|please|pls|bhaiya|bhai|ji|sir|only|yahan bhejo|pe bhejo|par bhejo|pe bhej do|par bhej do|mein|me)"
    r"|likh(?:o|na|iye|iyega| do| dena| dijiye| lo| lena| lijiye)|daal (?:do|dijiye)|लिख(?:िए|िये|ो|ना| दो| दीजिए| दीजिये| लो| लीजिए| देना)|डाल (?:दो|दीजिए)|போடுங்க|எழுதுங்க|எழுதிக்கோங்க|குறிச்சுக்கோங்க|है|हैं|में|कर दीजिए|कर दीजिये|कर दो|कर दें|kar do|kar dijiye|kardo|krdo|மாத்துங்க|மாத்திடுங்க|பண்ணுங்க|पर भेजिए|पर भेज दीजिए|पर भेज दो|पर भेजो|தான் சரி|தான்|ங்க|க்கு அனுப்புங்க|க்கு அனுப்புங்கள்|dhan|thaan)\s*$",
    re.I,
)
_ZERO = {"zero", "oh", "o", "shunya", "शून्य", "ज़ीरो", "जीरो", "பூஜ்யம்", "பூஜ்ஜியம்", "சைபர்", "ஜீரோ"}
PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")
_ABBREVIATION = re.compile(r"\b(h|no|d|opp|dr|st|rd|mr|mrs|nr|apt|bldg|ph|flr|sec|b|c|a)\.\s*", re.I)
HOUSE_BIT = re.compile(
    rf"(?:{L}(?:flat|house|h|door|d|plot|makaan|makan|ghar|veedu|veetu|kholi|haveli|कमरा|हवेली|कोठी|வீடு|டோர்|no|room|shop|villa|apartment|मकान|फ्लैट|घर|प्लॉट|வீட்டு|கதவு|பிளாட்|எண்)\.?\s*(?:no\.?|number|num|nambar|नंबर|नम्बर|नं\.?|எண்|நம்பர்|:|-|#|is|hai|है)*\s*)[\w/-]*\d[\w/-]*",
    re.I,
)
ENGLISH_CHAT = re.compile(
    r"\b(?:i|you|your|was|were|not|home|call|come|deliver|delivery|courier|boy|please|parcel|order|cash|pay|today|tomorrow|morning|evening|afternoon"
    r"|gaye|chale|aap|log|pahun?ch\w*|chahiye|nahi|bhej\w*|karo|kar|dena|mein tha|aana|kal|parso|aaj|tha|thi|wrong|galat|missing|correct)\b"
    r"|\b(?:hu|hoon|hun|hai|gaya|gayi|gya|galti|lag|likho|likhna|baaki|baki|sab|same|rest|wahi|rahega|mistake|instead|not|hoga|find|because|could|by mistake|extra|digit|typed|is|dhan|thaan|sollit\w*)\b"
    r"|नहीं|भेज|चाहिए|गलत|कल|परसों|था|थी|गया|गई|लग |लिख|वही|बाकी|रहेगा|गलती|ज़्यादा|ज्यादा|अंक|सही|है$|தான்|சரி|சொல்லி|அதே|எல்லாம்|மத்த|இல்ல|அனுப்பு|வேண்டும்|வேணும்|நாளை|தவறு|தப்பு|விட்டு|போச்சு",
    re.I,
)


class Address:
    def __init__(self):
        self.line1 = self.landmark = self.pincode = self.bad_pincode = ""
        self.house_only = False  # just a house number, to be merged into what we already have

    def __bool__(self):
        return bool(self.line1 or self.landmark or self.pincode or self.bad_pincode)


def looks_like_address(text):
    """A pincode, or a place noun together with a number or a comma list."""
    plain = PHONE.sub(" ", text.translate(_DIGITS))
    if PIN_LABELLED.search(plain) or PIN_ANY.search(plain):
        return True
    nouns = len(PLACE_NOUN.findall(plain))
    has_number = bool(re.search(r"\d", plain))
    return bool((nouns and has_number and not re.search(r"\b\d+\s*(?:baje|pm|am|बजे|மணி)", plain, re.I)) or (nouns >= 2 and "," in plain) or HOUSE_BIT.search(plain))


def names_landmark(text):
    """"near the post office", "SBI ke saamne", "landmark is ..."."""
    return bool(LANDMARK_BEFORE.search(text) or LANDMARK_AFTER.search(text) or LANDMARK_THERE_IS.search(text) or LANDMARK_AFTER_TA.search(text))


def is_sensitive(text):
    """May this hold a piece of someone's address? Then it must not go to an LLM, masked or not."""
    return bool(looks_like_address(text) or names_landmark(text) or PLACE_NOUN.search(text) or CITY_WORDS.search(text) or re.search(r"\d{3}", text.translate(_DIGITS)))


# "302 not 203", "302 instead of 203" keep the first; "203 nahi 302 hai", "203 ki jagah 302", "not 203 but 302" the second.
_THING = r"[\w/-]*\d[\w/-]*"
_KEEP_SECOND = re.compile(
    rf"(?:\bnot\s+({_THING})\s*(?:,|but|it'?s|it is)+\s*(?:it'?s |it is )?({_THING}))|({_THING})\s*,?\s*(?:nahi+n?|nhi|नहीं|नही|இல்ல\S*|illa\w*|ki jagah|ke badle|की जगह|के बदले|(?:is )?(?:galat|wrong|गलत|ग़लत|தப்பு|தவறு)(?: hai| h| है)?)\s*,?\s*(?:hai\s+|है\s+|it is\s+|it's\s+)?(?:balki\s+|बल्कि\s+)?({_THING})", re.I)
_KEEP_FIRST = re.compile(rf"({_THING})\s*,?\s*(?:(?:and |hai |है )?(?:not|instead of|rather than)|hai,? (?:na|not)|है,? न)\s+({_THING})(?:\s+(?:nahi+n?|nhi|नहीं))?", re.I)


# "flat number is 601", "flat number galat hai, 505 hoga"
_LABEL_IS = re.compile(
    rf"{L}(flat|house|home|door|ghar|tower|plot|फ्लैट|मकान)\s*(?:ka |का )?(?:number|no\.?|nambar|नंबर|नम्बर)?\s*(?:(?:is |hai |है )?(?:galat|wrong|incorrect|गलत|ग़लत)\s*(?:hai|h|tha|है|था)?|is|should be|to)\s*[,.:]?\s*(?:it is |it's |sahi |correct |yeh |ye )?(?=[A-Za-z]{{0,2}}[-/]?\d)", re.I)
_NEW_LANDMARK = re.compile(
    r"(?:landmark|लैंडमार्क|லேண்ட்\s?மார்க்|லேண்டுமார்க்|அடையாளம்)\s*(?:is |only |sirf |bas |to |सिर्फ |மட்டும் )*(?:change|badal\w*|wrong|galat|बदल\S*|गलत|மாத்து\S*|மாற்று\S*|தப்பு|தவறு)\s*(?:it |kar\w* |do |hai |है |कर\S* |(?:दो|दीजिए|दीजिये)(?=[\s,]) ?)*\s*(?:to\b)?\s*[,:.]?\s*(?=\S)", re.I)


def _resolve_contrast(text):
    """Keep only the right half of "X, not Y" so that the wrong number never reaches the courier."""
    text = _KEEP_SECOND.sub(lambda m: m[2] or m[4], text)
    text = _KEEP_FIRST.sub(lambda m: m[1], text)
    text = _LABEL_IS.sub(lambda m: "" if m[1].lower() in ("house", "home", "door", "ghar") else f"{m[1]} ", text)
    text = _NEW_LANDMARK.sub("landmark: ", text)
    text = re.sub(rf"{L}((?:near|opposite|behind|beside|next to|landmark)\s[^,.;।\n]*?)\s+(?:not|instead of)\s+[^,.;।\n]+", r"\1", text, flags=re.I)
    return re.sub(rf"{L}(near|opposite|behind|landmark(?:\s+is)?)\s+[^,.;।\n]+?\s+(?:nahi+n?|nhi)\s*,?\s+(?=\S)", r"\1 ", text, flags=re.I)


def is_correction(text):
    """"302 is wrong, it is 203", or just "203" when we asked what to correct."""
    plain = text.translate(_DIGITS)
    return _resolve_contrast(plain) != plain or bool(re.fullmatch(rf"\W*{_THING}\W*", plain) and len(plain.strip()) <= 7)


def parse(text, asked="", bare=False):
    """`asked` is the field we just requested. bare: nothing marks the text as an address, so take it
    as that field only if it reads like a name or number and not like a sentence."""
    found = Address()
    rest = PHONE.sub(" ", _resolve_contrast(text.translate(_DIGITS)))
    if bare and asked != "pincode" and (ENGLISH_CHAT.search(rest) or len(rest.split()) > 10):
        return found
    rest = _ABBREVIATION.sub(lambda m: f"{m[1]}\u2024 ", rest)  # protect "H.No. 14" from sentence splitting
    rest = _take_pincode(rest, found, asked)
    rest = _take_landmark(rest, found)
    found.line1 = _clean_line1(rest)
    if asked == "pincode" and (found.pincode or found.bad_pincode) and not PLACE_NOUN.search(found.line1):
        found.line1 = ""  # "typed one digit extra, it is 641012"
    if asked == "landmark" and not found.landmark and found.line1 and not HOUSE_BIT.search(found.line1):
        found.landmark, found.line1 = found.line1, ""
    elif asked == "landmark" and not found.landmark and not found.line1:
        left = _tidy(rest)
        found.landmark = left if len(left) > 3 or left.isascii() else ""  # not a stray "है"
    elif asked == "line1" and not found.line1:
        found.line1 = _tidy(rest)
    if asked == "correction" and ENGLISH_CHAT.search(found.line1):
        # never store a sentence as an address: take the house number out of it, or ask what to change
        house = HOUSE_BIT.search(found.line1)
        found.line1 = _tidy(house[0]) if house else ""
    if found.line1 and "," not in found.line1:
        found.house_only = bool(HOUSE_BIT.fullmatch(found.line1) or re.fullmatch(r"[A-Za-z]?[-/ ]?\d{1,4}[-/]?\w{0,3}", found.line1))
    return found


def spoken_digits(text):
    """"char ek ek zero zero panch" -> 411005"""
    digits = [("0" if t.lower() in _ZERO else str(schedule.NUMBER_WORDS.get(t.lower(), ""))) for t in re.findall(r"[^\s,.-]+", text)]
    joined = "".join(d for d in digits if len(d) == 1)
    return joined if len(joined) >= 4 and len(joined) == len([d for d in digits if d]) else ""


def _take_pincode(text, found, asked):
    if asked == "pincode" and not re.search(r"\d", text):
        text = spoken_digits(text) or text
    labelled = list(PIN_LABELLED.finditer(text))
    plain = list(PIN_ANY.finditer(text))
    good = [m for m in labelled if len(m[1].replace(" ", "")) == 6] or plain
    if good:
        chosen = good[-1]
        found.pincode = chosen[1].replace(" ", "")
        for m in sorted(good, key=lambda m: -m.start()):
            text = text[: m.start()] + " , " + text[m.end():]
    else:
        wrong = labelled or (list(PIN_WRONG_LENGTH.finditer(text)) if asked == "pincode" or PLACE_NOUN.search(text) or "," in text else [])
        if not wrong and asked == "pincode":
            wrong = list(re.finditer(r"(?<!\d)(\d{3,8})(?!\d)", text))
        if wrong:
            found.bad_pincode = wrong[-1][1].replace(" ", "")
            text = text[: wrong[-1].start()] + " , " + text[wrong[-1].end():]
    return re.sub(rf"{L}{_PIN_LABEL}{R}{_LABEL_GLUE}(?:is|hai|है|wrong|galat|गलत)?", " , ", text, flags=re.I)


# "my PG is opposite DLF gate 3": the landmark is the gate
_OWN_PLACE = re.compile(r"^(?:my|our|mera|mere|hamara|hamare|मेरा|मेरे|हमारा|हमारे|என்|எங்க|எங்கள்|en|enga)\s+(?:pg|flat|house|home|ghar|office|building|hostel|room|shop|पीजी|फ्लैट|फ़्लैट|घर|मकान|ऑफिस|बिल्डिंग|हॉस्टल|कमरा|दुकान|வீடு|பிஜி|ஆபீஸ்|ஹாஸ்டல்|veedu)\s+(?:is\s+)?(?=\S)", re.I)


def _take_landmark(text, found):
    for pattern in (LANDMARK_THERE_IS, LANDMARK_BEFORE, LANDMARK_AFTER, LANDMARK_AFTER_TA):
        for m in pattern.finditer(text):
            name = _tidy(_strip_after(m[1]))
            name = _OWN_PLACE.sub("", re.sub(r"^(?:ke|k|के|the|a|ek|एक|ஒரு|oru)\s+", "", name, flags=re.I))
            if len(name) >= 2 and not re.fullmatch(r"(?:(?:my|mere|mera|hamara|hamare|the|ghar|house|home|it|here|you|your|मेरा|मेरे|हमारा|हमारे|घर|வீடு|வீட்டு|எங்க|என்)\s*)+", name, re.I) and not ENGLISH_CHAT.search(name):
                found.landmark = name
                return text[: m.start()] + " , " + text[m.end():]
    return text


def _strip_after(name):
    """"landmark Hanuman temple ke paas": drop the second marker."""
    name = re.sub(rf"\s+(?:{_AFTER}){R}.*$", "", name, flags=re.I)
    return re.sub(rf"(?:-?க்கு)?\s+(?:{_AFTER_TA}){R}.*$", "", name, flags=re.I)


def _clean_line1(text):
    """Keep the comma pieces that belong to an address; drop greetings, complaints and the city."""
    pieces, chatty_places = [], []
    for sentence in re.split(r"[.;:।\n!?]+(?:\s+|$)|\n|\s+[-–]+\s+", text):
        kept_in_sentence = []
        for piece in sentence.split(","):
            piece = re.sub(r"^([\w/-]*\d[\w/-]*)\s+(?:number|no|नंबर|नम्बर)$", r"\1", _tidy(piece), flags=re.I)
            if not piece or CITY_WORDS.fullmatch(piece):
                continue
            is_place = bool(PLACE_NOUN.search(piece) or HOUSE_BIT.search(piece) or re.fullmatch(r"#?\s?[A-Za-z]{0,2}[-/ ]?\d{1,4}(?:[-/ ]?\w{1,4})?", piece))
            chatty = bool(ENGLISH_CHAT.search(piece))
            if is_place and len(piece.split()) <= 3 and not ENGLISH_CHAT.search(re.sub(r"\b(?:order|home|courier|cash|same|call)\b", "", piece, flags=re.I)):
                chatty = False  # "Order Lane" is a street
            if chatty:  # "plot 22 nahi 27 hai": only useful if nothing cleaner turns up
                if is_place and re.search(r"\d", piece):
                    chatty_places.append(piece)
                continue
            if is_place or kept_in_sentence or re.match(r"[A-Z]", piece) or re.search(r"\d", piece):
                kept_in_sentence.append(piece)
        if any(PLACE_NOUN.search(p) or re.search(r"\d", p) for p in kept_in_sentence):
            if not any(PLACE_NOUN.search(p) or re.search(r"\d", p) for p in pieces):
                pieces = []  # a name or a greeting in the sentence before
            pieces += kept_in_sentence
        elif not pieces:
            pieces = kept_in_sentence
    pieces = pieces or chatty_places
    if not any(PLACE_NOUN.search(p) or re.search(r"\d", p) for p in pieces):
        return ""
    return ", ".join(p for i, p in enumerate(pieces) if p not in pieces[i + 1:])  # said twice: keep the later one


def _tidy(piece):
    piece = piece.replace("\u2024", ".")
    previous = None
    while previous != piece:
        previous = piece
        piece = NOISE_START.sub("", piece).strip(" ,:;-–=.\t\n\"'()")
        piece = NOISE_END.sub("", piece).strip(" ,:;-–=\t\n\"'()")
        piece = re.sub(r"\s+(?:and|aur|और|மற்றும்)$|^(?:mera ghar|my house|my home|मेरा घर|எங்க வீடு)\s+", "", piece, flags=re.I)
    return re.sub(r"\s+", " ", piece)


_PART = re.compile(rf"^(flat|house|tower|block|wing|floor|sector|phase|plot|door|street|gali|गली|फ्लैट|मकान|सेक्टर|टावर|ब्लॉक|பிளாட்|டவர்|பிளாக்){R}", re.I)


def merge_line1(old, new, house_only):
    """"House number is 41, not 14" replaces the first piece; a full address replaces everything."""
    if not old:
        return new
    first = old.split(",")[0]
    if re.fullmatch(_THING, new) and (HOUSE_BIT.match(first) or re.match(rf"\s*#?{_THING}", first)):
        return re.sub(_THING, new, old, count=1)  # just "505": swap the number, keep the word "Flat"
    label = _PART.search(new)
    if label and "," not in new:  # "tower B" replaces "tower C" and leaves the rest alone
        pieces = [p.strip() for p in old.split(",")]
        for i, piece in enumerate(pieces):
            same = re.search(rf"{L}{re.escape(label[1])}{R}\s*(?:no\.?|number|num|नंबर|नम्बर|நம்பர்|எண்|-)?\s*[^\s,]+", piece, re.I)
            if same:
                pieces[i] = piece[: same.start()] + new + piece[same.end():]
                return ", ".join(pieces)
    if not house_only:
        return new if "," in new or HOUSE_BIT.search(new) else f"{old}, {new}"
    first, _, tail = old.partition(",")
    if HOUSE_BIT.search(first) or re.fullmatch(r"\s*#?[A-Za-z]{0,2}[-/ ]?\d[\w/-]*\s*", first):
        return f"{new},{tail}" if tail else new
    return f"{new}, {old}"


def has_house_number(line1):
    return bool(re.search(r"\d", line1.translate(_DIGITS)))


def city_for(pincode, fallback):
    return CITIES.get(pincode[:3], fallback)
