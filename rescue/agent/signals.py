"""What does the customer want? Keyword signals in English, Hinglish, Hindi, Tamil and Tanglish.

Order matters only in brain.py; here every signal is read independently.
"""
import re

from . import address, consent, schedule
from .schedule import words

# STOP = a contact word and a stopping word in the same clause. Lists of whole phrases missed too much.
_CONTACT = (
    r"\b(?:messag\w*|sms|texts?|texting|whatsapp|notifications?|updates?|spam|contact\w*|ping(?:s|ing)?|write to me|alerts?)\b"
    r"|(?:मैसेज|मेसेज|मैसेज़|मेसेज़|संदेश|सन्देश|एसएमएस|व्हाट्सएप|व्हाट्सऐप|वॉट्सऐप|संपर्क|सम्पर्क|कॉन्टैक्ट|लिखना)|sampark"
    r"|(?:மெசேஜ|மெஸேஜ|மேசேஜ|செய்தி|எஸ்எம்எஸ்|வாட்ஸ்அப்|வாட்ஸப்|தொடர்பு)\S*"
)
_STOPPER = (
    r"\b(?:stop\w*|quit|cease|discontinue|end|no more|don't|do not|never|not (?:want|wish|like|interested|need)|no need|block|enough|mat|na|band|bandh|nahi (?:chahiye|karna|bhej\w*|kar\w*|do|dena)|rok\w*|chhod\w*)\b"
    r"|(?<!\S)(?:मत|न|ना)(?!\S)|बंद|रोक|छोड़|(?:स्टॉप|स्टाप) (?:कर|कीजिए)|नहीं (?:चाहिए|भेज\S*|कर\S*)"
    r"|நிறுத்\S*|அனுப்பாத\S*|பண்ணாத\S*|போடாத\S*|(?:அனுப்ப|பண்ண|போட)\s*(?:வேண்டாம்|வேணாம்|கூடாது)|வர(?:வே)?\s*கூடாது|வரக்கூடாது|தேவையில்ல\S*|தேவை இல்ல\S*|ஸ்டாப்"
    r"|\b(?:anup+a+dh?\w*|pan+a+dh?\w*|niru\w*|(?:vara|anup+a|pan+a)\s?ko+da+dh?u)\b"
)
_NOT_STOP = re.compile(  # messages that never arrived, or the wrong thing being stopped
    r"\bstop (?:wasting|the delivery|delivery|the order|order|lying|joking|making|the parcel)|\b(?:did(?:n't| not)|never|haven't) (?:get|got|receive\w*|see|saw|seen)\b|\bnahi (?:mila|mili|aaya|aayi|dekha|padha|pata)|नहीं (?:मिला|आया|देखा|पढ़ा)|(?:வரல|கிடைக்கல|பார்க்கல)(?!\S)", re.I)
_REMOVE_ME = re.compile(
    r"\b(?:remove|delete|take|strike|block|drop)\b.{0,25}\b(?:number|no|contact|list|me off|me from)\b|\b(?:number|contact|list)\b.{0,35}\b(?:hata|nikal|delete|remove|block)\w*"
    r"|(?:नंबर|नम्बर|लिस्ट|सूची)[^।.!?]{0,35}(?:हटा|डिलीट|निकाल|काट)|(?:நம்பர|எண்|லிஸ்ட்)[^.!?]{0,40}(?:நீக்|எடுத்து|தூக்|டெலீட்|ரிமூவ்)", re.I)
_NOTHING_MORE = re.compile(  # "from now on, nothing"
    r"\b(?:don't|do not|never)\s+(?:send|write|text|disturb|bother)\b.{0,20}\b(?:anything|any ?more|again|this number)\b|\b(?:aage se|ab se|dobara|phir se)\b.{0,25}\b(?:kuch|koi|contact|call)\b.{0,20}\b(?:mat|na|nahi)\b|\b(?:ye|yeh)\s+(?:sab\s+)?bhejna\s+band\b|\bstop bhejna\b|\bbhejna band\b"
    r"|(?:आगे से|अब से|दोबारा).{0,25}(?:कुछ|कोई|संपर्क).{0,20}(?:मत|न|नहीं)|(?:இனி|இனிமே\S*).{0,30}(?:எதுவும்|எதுவுமே|ஒன்னும்).{0,20}(?:அனுப்பாத|வேண்டாம்|பண்ணாத)|\bini\w*\b.{0,30}\b(?:anup+a+dh?|pan+a+dh?)\w*", re.I)
_JUST_STOP = re.compile(
    r"^\W*(?:(?:please|pls|plz|just|kindly|enough|ok)\W+)*stop(?:\s+(?:it|now|this|please|pls|plz|sir|bhai|kar\w*|karo|do|dijiye|immediately))*\W*$|^\W*STOP\b|\bplease stop\W*$|\bunsubscribe\b|\bopt(?:ing)?[\s-]?(?:me\s+)?out\b|\bstop\b.{0,12}\b(?:sending|contacting|bothering)\b"
    r"|^\W*(?:स्टॉप|स्टाप|बंद करो|बंद कीजिए|बस करो)(?:\s+(?:करो|कर|दो|प्लीज))*\W*$|अनसब्सक्राइब|^\W*(?:ஸ்டாப்|நிறுத்து|நிறுத்துங்க|நிறுத்துங்கள்)(?:\s+(?:பண்ணு|பண்ணுங்க|பண்ணுங்கள்|ப்ளீஸ்))*\W*$")
_CONTACT_RE, _STOPPER_RE = re.compile(_CONTACT, re.I), re.compile(_STOPPER, re.I)


def wants_to_stop(raw):
    """A clear request for no more messages. Checked on every message before anything else."""
    text = normalise(raw)
    if _JUST_STOP.search(text) or re.search(_JUST_STOP.pattern, text, re.I) and not text.strip().lower().startswith("stop "):
        return not _NOT_STOP.search(text)
    for clause in re.split(r"[,.;!?।\n]+", text):
        if _NOT_STOP.search(clause):
            continue
        if _REMOVE_ME.search(clause) or _NOTHING_MORE.search(clause):
            return True
        contact, stopper = _CONTACT_RE.search(clause), _STOPPER_RE.search(clause)
        if contact and stopper and abs(contact.start() - stopper.start()) <= 45:
            return True
        # "மெசேஜ் வேண்டாம்", "koi message nahi": the refusal must sit right next to the message word
        if re.search(rf"(?:{_CONTACT})\s*(?:எதுவும்\s*|எனக்கு\s*)?(?:வேண்டாம்|வேணாம்|வேண்டா(?!\S)|venam|vendam|nahi\s*$|நிறுத்)", clause, re.I):
            return True
    return False


# --- offers of money, in a customer's question or in something the desk is about to send ---
_CHARGE = r"(?:delivery|shipping|cod|extra)?\s*(?:charges?|fees?|cost)|delivery|shipping|price|rate|amount|bill|daam|dam|keemat|paise|paisa"
BARGAIN = re.compile(
    rf"\b(?:remove|waive|reduce|lower|cut|less|skip|drop|don't charge)\b.{{0,20}}\b(?:{_CHARGE})\b|\bno (?:delivery |shipping |cod |extra )?(?:charges?|fees?|cost)\b|\b(?:{_CHARGE})\b.{{0,15}}\b(?:free|off|waive|maaf|kam|mat lo|na lo|mat lena|hata\w*|half|aadha)\b"
    r"|\bfree\s+(?:kar\w*|kr\w*|do|de|mein)\b|\bsast[aie]\b|\b(?:for|in|only|sirf|bas)?\s*\d{2,5}\s*(?:rs|rupees|rupaye|rupay|/-)?\s*(?:mein|me|ma)\s+(?:de|do|dedo|lunga|lungi|dena)\w*|\b(?:give|take|do) it (?:for|at)\s+(?:rs\.?\s*)?\d{2,5}\b|\bbest price\b|\btake only\b.{0,12}\d"
    r"|(?:दाम|कीमत|रेट|पैसे|प्राइस|चार्ज)[^।.!?]{0,15}(?:घटा|कम|आधा|माफ|माफ़|हटा)|रियायत|सस्ता|डिलीवरी फ्री|(?:விலை|ரேட்|காசு|டெலிவரி சார்ஜ்|சார்ஜ்)[^.!?]{0,15}(?:குறை|கம்மி|வேண்டாம்|பாதி)|சலுகை", re.I)


def promises_something(text):
    """For the desk's own messages: does this offer money or something free?"""
    denies = re.search(r"\b(?:cannot|can't|can not|not able|no|don't|unable|nahi)\b|नहीं|முடியாது|இல்லை", text, re.I)
    return bool(DISCOUNT.search(text) or REFUND.search(text) or BARGAIN.search(text)) and not denies


ABUSE = re.compile(
    r"நேரத்\S* வீணாக்\S*|தண்டங்\S*|தண்டம்|"
    r"\b(?:idiots?|stupid|fools?|useless|pathetic|rubbish|garbage|nonsense|bloody|shit\w*|bull\s?shit|fuck\w*|f\*+k\w*|wtf|bastards?|assholes?|damn|dumb|morons?|losers?|jokers?|cheats?|cheaters?|thie(?:f|ves)|disgusting|ridiculous"
    r"|worst|hell|get lost|shut up|wast\w+ (?:of )?(?:my |our )?time|irritating|harass\w*|sick of (?:you|this)|fed up|leave me alone|terrible|horrible|third class|crap"
    r"|bekaa?r|bakwaa?s|pagal|paagal|dimaa?g\s+(?:mat|na|ka|kha\w*|kharab)|chutiy\w*|bhosd\w*|madarch\w*|behench\w*|bhench\w*|mc|bc|gaa?nd\w*|saa?le|saa?lo|kutt[aeiy]\w*|kamin\w*|haraa?m\w*|ullu\w*|gadh[aeo]\w*|nikamm\w*|faltu|ghatiya"
    r"|chor|choro|nautanki|tang (?:mat|kar)\w*|pareshaa?n (?:mat|kar)\w*|sar? (?:mat )?kha\w*|bhaa?d m(?:ein|e|ai)n?|bewa?koof\w*|bevkuf\w*|narak|fraud ho|kachr[ae]|waqt barbaa?d|time (?:waste|khoti|barbaa?d)|baar baar (?:message|msg|call)"
    r"|loosu|muttal\w*|thollai|naaye|poda|podi|podaa|otha|thevdiya|punda|waste fellows?|kevalam\w*|erichal|mokka|saavu)\b"
    r"|बेकार|पागल|बकवास|परेशान (?:मत|कर)|दिमाग|दिमाग़|साले|सालों|कुत्ते|कमीन\S*|चूतिय|निकम्म|गधे|गधों|घटिया|फालतू|फ़ालतू|हरामी|हरामखोर|चोर|तंग (?:मत|कर)|वक्त बर्बाद|समय बर्बाद|टाइम (?:वेस्ट|खराब|बर्बाद)|नालायक|मूर्ख|उल्लू|भाड़ में|बेवकूफ|बेवक़ूफ़|फ्रॉड हो|कचरा|नरक|सिर (?:मत )?खा|बार-?\s?बार (?:मैसेज|मेसेज|फोन|फ़ोन)"
    r"|பயனற்ற|தொல்லை|முட்டாள்|லூசு|நாயே|நாய்ங்க|பைத்திய|எரிச்சல்|கேவலம|மோசமான|மட்டமான|வேஸ்ட்|டைம் வேஸ்ட்|திருட|ஏமாத்து|ஏமாற்று|போடா|உருப்பட|சாவு|கடுப்ப|மூளை இல்ல|அறிவு இல்ல|அறிவில்ல|நேரத்தை வீண|நேரம் வீண|தண்டம்|வெட்டி|கிறுக்க|நாசமா|முண்ட|பரதேசி|நாய்களா|கெட்ட|செருப்ப|பொறுக்கி|மடைய|போங்கடா|சனிய",
    re.I,
)
# "Is this a scam?" is a fair question, not abuse.
WHO = re.compile(
    r"\bwho (?:is this|are you|r u|r you|this)\b|\b(?:is this|are you)\s+(?:a\s+)?(?:real|genuine|scam|fraud|fake|bot|robot|legit)|\b(?:scam|fraud)\b.*\?|\bkaun (?:ho|hai|bol)|\baap kaun|\bkaun\s*\?|कौन (?:हो|है|हैं|बोल)|आप कौन|फ्रॉड|யாரு?(?:ங்க)?\s*(?:இது|பேசு\S*|நீங்க)|யார் (?:நீங்க|இது|பேச)|நீங்க யாரு?|நீங்கள் யார்|yaaru (?:neenga|idhu)|neenga yaaru",
    re.I,
)
WHICH_ORDER = re.compile(
    r"\b(?:which|what) (?:order|parcel|product|item|package|courier)|\bwhat(?:'s| is) (?:this|it|in it|inside)|\bwhat did i order|\b(?:kaunsa|konsa|kaun sa|kon sa|kya) (?:order|parcel|saman|samaan|product|item)|\bkya hai (?:isme|ye|yeh)|\border kya"
    r"|\b(?:parcel|packet|package|box|order) (?:mein|me) kya\b|\bwhat(?:'s| is) inside\b|\bwho sent\b|किस (?:चीज़|चीज)|किसने भेज|(?:पार्सल|पैकेट|ऑर्डर|डिब्बे) में क्या|किसका (?:पार्सल|ऑर्डर)"
    r"|(?:कौन\s?सा|कौनसा|क्या) (?:ऑर्डर|पार्सल|सामान|आर्डर)|इसमें क्या|என்ன (?:ஆர்டர்|பார்சல்|பொருள்)|எந்த (?:ஆர்டர்|பார்சல்)|enna (?:order|parcel)|endha (?:order|parcel)",
    re.I,
)
HOW_MUCH = re.compile(
    r"\bhow much\b|\bwhat(?:'s| is) the (?:amount|price|total|cod)|\bamount\s*\?|\bkitn[ae] (?:paisa|paise|rupaye|rupay|dena|dene|ka|hai|amount|cash|hua|hue)|कितन[ाे] (?:पैसा|पैसे|रुपये|रुपए|देना|देने|का|है|हुआ)|எவ்வளவு|evlo|evvalavu",
    re.I,
)
HOW_LONG = re.compile(  # "how much time will it take" is about the day, not the money
    r"\bhow much (?:more )?(?:time|longer)\b|\bkitn[ae] (?:time|samay|din|der)\b|कितन[ाेी] (?:समय|टाइम|दिन|देर)|எவ்வளவு (?:நேர|நாள்)\S*|\bev(?:lo|valavu) (?:nera\w*|naa?l)\b", re.I)
WHEN = re.compile(
    r"\bwhen (?:will|is|are|can|do)\b|\bwhere is (?:my|the)\b|\bwhat time\b|\btrack\b|\bstatus\b|\bkab (?:tak |aa|aay|mil|del|hog|bhej)|\b(?:kahan|kaha|kidhar) (?:hai|h|tak|pahu\w*)\b|\bkitne baje (?:aa\w*|tak|del\w*)|कब (?:तक|आ|मिल|डिलीवर|होग|भेज)|कहाँ है|कहां है|எப்(?:போ|பொழுது|போது|ப) (?:வரும்|வருவ|வர|டெலி|கிடை)|எங்க இருக்கு|eppo (?:varum|varuv|delivery)",
    re.I,
)
HUMAN = re.compile(
    r"ह्यूमन|ஹியூமன்|ஹ்யூமன்|"
    r"\b(?:human|real person|agent|executive|representative|manager|supervisor|customer (?:care|service|support)|helpline|toll\s?free)\b"
    r"|\b(?:talk|speak|connect me|transfer me)\s+(?:to|with)\b|(?<!even )(?<!not )(?<!n't )(?<!nt )(?<!never )(?<!nobody )\bcall me\b(?!\s+(?:before|when|after|on reaching|once|b4))|\b(?:give me a|need a) call\b(?!\s+before)"
    r"|\bbaat (?:karni|karna|karao|karwa\w*|kara\w*)|\bcall kar(?:o|iye|na|do)?\s+(?:mujhe|please)|\binsaan\b|बात (?:करनी|करना|करा|करवा)|कस्टमर केयर|मैनेजर|इंसान से|किसी से बात"
    r"|பேசணும்|பேச வேண்டும்|பேச விரும்ப|கஸ்டமர் கேர்|மேனேஜர்|pesanum|pesa venum",
    re.I,
)
DISCOUNT = re.compile(
    r"\bdiscounts?\b|\bdisc\b|\d+\s*(?:%|percent|rs|rupees|rupaye)\s*(?:off|less|kam|discount|cashback|back)|%\s*off|\boffers?\b|\bcoupons?\b|\bcash\s?back\b|\b(?:make|any|little|bit|give) (?:it )?cheaper\b|\b(?:reduce|lower|less|negotiate|cut)\s+(?:the\s+|some\s+)?(?:price|amount|cost|rate|bill|money|charge)|\b(?:price|amount|rate|cost)\s+(?:thoda |thodi |kuch |bahut )?(?:kam|less|reduce|down)|\bcompensat\w*|\bvoucher\b"
    r"|\b(?:kuch|thoda|thode|paise|paisa|rate|daam|dam|rupaye|rupees)\s+(?:\w+\s+)?kam\s+(?:kar\w*|ho\w*|kr\w*|do|lo)|\bkam\s+(?:kar\w*|kr\w*|mein|me|paise)\b|\bchh?oo?t\s+(?:do|de|mil|dila|doge|dijiye|chahiye)\w*|\bfree\s+(?:mein|me|delivery|shipping|gift|main|of cost)|\bfor free\b|\bmuft\b|\bdelivery (?:charge|charges|fee) (?:hata|maaf|remove|waive)\w*|\bwaive\b|\bextra (?:gift|item)\b"
    r"|छूट(?! ग| जा| र)|डिस्काउंट|डिस्काऊंट|ऑफर|कूपन|कैशबैक|(?:दाम|कीमत|पैसे|रेट|रुपये|रुपए|थोड़ा|कुछ|प्राइस)\s*(?:\S+\s+)?कम|कम\s+(?:कर|में|पैसे|दाम|कीजिए)|मुफ़्त|मुफ्त|फ्री|फ़्री|मुआवज"
    r"|தள்ளுபடி|டிஸ்கவுண்ட்|டிஸ்கவுன்ட்|ஆஃபர்|ஆபர்|கூப்பன்|கேஷ்பேக்|(?:விலை|ரேட்|காசு|பணம்|ரூபாய்)\S*\s*(?:\S+\s+)?(?:குறை|கம்மி)|கம்மி பண்ண|கம்மியா|குறைச்சு|குறைத்த|இலவச|ஃப்ரீ|ஃபிரீ|thallupadi|kammi\s?pan\w*|kammiya|korach\w*|ilavasam",
    re.I,
)
REFUND = re.compile(
    r"\brefund\w*|\b(?:rupa?y\w*|rupees|rs|charges?|amount)\s+(?:mujhe\s+)?(?:wapa?s|vapa?s|lauta\w*|back)\b|(?:रुपये|रुपए|रुपया|चार्ज)\s*(?:मुझे\s*)?(?:वापस|लौटा)|\bmoney back\b|\b(?:return|give back)\s+(?:my\s+)?money\b|\bpais[ae]\s+(?:wapa?s|vapa?s|lauta\w*|return)|रिफंड|रिफ़ंड|पैसे?ा?\s*(?:वापस|लौटा|वापिस)|ரீஃபண்ட்|ரீபண்ட்|ரிஃபண்ட்|ரீஃபன்ட்|(?:பணத்தை|பணம்|காசு|காசை)\s*(?:திருப்பி|திரும்ப|ரிட்டர்ன்)|panam thirup+i|kaasu thirup+i",
    re.I,
)
ALREADY_PAID = re.compile(
    r"\b(?:already|have|had)\s+(?:already\s+)?(?:paid|made (?:the )?payment)|\bpaid already\b|\bpayment (?:is |was )?(?:already )?(?:done|made|completed)\b|\b(?:pehle hi|already)\s+(?:\w+\s+)?(?:pay|payment|paisa|paise)\b(?!\s+kar\s?(?:d[ou]\w*|l[ou]\w*|sakt\w*|na\b))|\bpayment (?:ho (?:gaya|chuka|gyi|gayi)|kar (?:diya|chuka|di))"
    r"|पहले (?:ही|से)\s*(?:\S+\s+)?(?:पेमेंट|भुगतान|पैसे)(?!\s+(?:कर|दे)\s*(?:दूँ|दूं|दो|सक|लूँ|लूं))|(?:पेमेंट|भुगतान) (?:हो गया|कर दिया|कर चुक)|ஏற்கனவே (?:பணம்|பே|கட்டி|செலுத்தி)|already pay pann",
    re.I,
)
ALREADY_GOT = re.compile(
    r"\b(?:already|have)\s+(?:received|got|delivered|been delivered)\b|\breceived (?:it|the parcel|my parcel|already)|\b(?:parcel|order|saman|samaan)\s+(?:to\s+|toh\s+)?(?:mil (?:gaya|chuka|gya)|aa (?:gaya|chuka))|\bmil (?:gaya|chuka) hai"
    r"|(?:पार्सल|ऑर्डर|सामान)\s*(?:तो\s*)?(?:मिल (?:गया|चुका)|आ (?:गया|चुका))|(?:பார்சல்|ஆர்டர்) (?:வந்துடுச்சு|கிடைச்சிடுச்சு|கிடைத்துவிட்டது|வந்துவிட்டது)|ஏற்கனவே (?:கிடை|வந்து|வாங்கி)",
    re.I,
)
NO_ATTEMPT = re.compile(
    r"\b(?:no ?one|nobody|no body|no delivery (?:boy|guy|person)|courier (?:never|didn'?t|did not)|delivery (?:boy|guy|man|person) (?:never|didn'?t|did not))\s*(?:came|come|called|call|visited|rang|contacted|even)?\b|\bnever (?:came|called|visited)\b|\bno (?:call|one called)\b(?! before)|\bi (?:was|am) (?:at )?home (?:all|whole|the whole|entire)"
    r"|\bkoi (?:bhi )?(?:nahi|nhi|nai|nahin) aaya|\bkoi aaya (?:hi )?(?:nahi|nhi)|\bkoi call nahi|\bkisi ne (?:call|phone) nahi|\bcall (?:hi |bhi )?(?:nahi|nhi) (?:aaya|kiya)|\bghar (?:pe|par|pr) hi (?:tha|thi|the)"
    r"|कोई (?:भी )?(?:नहीं|नही) आया|कोई आया (?:ही )?नहीं|कोई (?:कॉल|फोन|फ़ोन) नहीं|किसी ने (?:कॉल|फोन|फ़ोन) नहीं|(?:कॉल|फोन|फ़ोन) (?:ही |भी |तक )?नहीं (?:आया|किया)|घर (?:पर|पे) ही (?:था|थी|थे)"
    r"|யாரும் வர(?:ல|வில்லை|லை)|யாருமே வர|(?:கால்|போன்|ஃபோன்) (?:பண்ணல|வரல|வரவில்லை|பண்ணவே இல்ல|பண்ணவில்லை)|வீட்ல(?:யே)? தான் இருந்தே|yaarum varala|yarum varala|call varala",
    re.I,
)
PAY_ONLINE = re.compile(
    r"\bonline\b|\bupi\b|\bg\s?pay\b|\bgoogle\s?pay\b|\bphone\s?pe\b|\bpay\s?tm\b|\bbhim\b|\bpre\s?paid\b|\bqr\b|\bnet\s?banking\b|\b(?:credit|debit)\s?card\b|\bby card\b|\bcard\s+(?:se|payment|accept)|\bpay(?:ment)?\s?(?:link|now|right away|digitally)|\b(?:link|qr|scanner)\s+(?:bhej\w*|send|share|de|do|dena|please|pls|anup\w*)\b|\b(?:send|share|give)\s+(?:me\s+)?(?:\w+\s+){0,3}?(?:link|qr)\b|\bdigital(?:ly)? pay"
    r"|\b(?:scan|swipe|qr|scanner)\b|\b(?:accept|take|have|by|with|use|through)\s+(?:a\s+)?(?:card|cards)\b|\bcard\s+(?:chalega|hai|doon|kar\w*|swipe|pe)|\b(?:bank|account) transfer\b|\bpay (?:by|from|through|using|via) (?:my )?(?:phone|mobile)|\bother way to pay\b|\bphone\s?pay\b|\bfone\s?pe?\b|\b(?:mobile|phone) se (?:pay|payment|paise)"
    r"|स्कैन|भीम ऐप|भीम एप|नेट बैंकिंग|(?:मोबाइल|फोन|फ़ोन) से (?:पैसे|पेमेंट|भुगतान)|இணைய\S*|டிஜிட்டல்|நெட் ?பேங்க\S*|ஸ்கேன்|க்யூஆர்|முன்கூட்டியே|(?:போன்|மொபைல்) மூல\S*"
    r"|ऑनलाइन|ऑन लाइन|यूपीआई|यूपीआइ|गूगल पे|जीपे|फोनपे|फ़ोनपे|फोन पे|पेटीएम|प्रीपेड|लिंक|क्यूआर|कार्ड से"
    r"|ஆன்லைன்|ஆன்லைனில்|ஆன்லைன்ல|யுபிஐ|யூபிஐ|ஜிபே|ஜீபே|கூகுள் ?பே|போன்பே|ஃபோன்பே|போன் பே|பேடிஎம்|பிரீபெய்\S*|ப்ரீபெய்\S*|ப்ரிபெய்\S*|லிங்க்|கார்டு|கார்ட்",
    re.I,
)
KEEP_CASH = re.compile(
    r"(?:ரொக்க|கேஷ|பண)(?:மா|மாவே|ா|ாவே)(?:க)?\s*(?:தர|குடு|கொடு|தான்)\S*|"
    r"\b(?:not|no|don'?t want to|can'?t|cannot|won'?t)\s+(?:do\s+|pay\s+|use\s+)?(?:pay\s+)?(?:online|upi|gpay|prepaid)|\bonline\s+(?:payment\s+)?(?:nahi|nhi|nai|mat|not|venam|vendam|mudiyathu)|\bupi\s+(?:nahi|nhi|not)|\b(?:only|just)\s+cash\b|\bcash (?:only|hi|ready|on delivery (?:only|hi)|rakh\w*|dunga|dungi|denge|de dunga|de dungi|arranged|is ready|available now|will be ready|ho jayega|hai ab|dhan|thaan|tharen|tharuven|kudukren)"
    r"|\b(?:have|got|keep|arrange\w*|pay|ready with|with|in)\s+(?:the\s+)?cash\b(?! (?:nahi|nhi))|\bcash (?:se|mein|me) (?:hi )?(?:pay|de\w*|dunga|dungi)"
    r"|(?:कैश|नकद|नगद) (?:ही|तैयार|दूँगा|दूंगा|दूँगी|दूंगी|दे दूँगा|दे दूंगा|दे दूँगी|दे दूंगी|रख|है अब|मिल जाएगा)|ऑनलाइन (?:नहीं|मत)|(?:கேஷ்|பணம்|ரொக்கம்) (?:ரெடி|தயார்|தரேன்|தருவேன்|குடுக்குறேன்|கொடுக்கிறேன்|தான்|ரெடியா|வெச்சிரு|வைத்திரு|தர்றேன்)|ஆன்லைன்(?:ல)? (?:வேண்டாம்|முடியாது|வேணாம்)",
    re.I,
)
NO_CASH = re.compile(r"\b(?:chh?utt?[ae]|khull?[ae])\b.{0,25}\b(?:nahi|nhi|problem|dikkat|kam)\b|(?:छुट्ट|खुल्ल)\S*.{0,25}(?:नहीं|दिक्कत|परेशानी|कम)|(?:கேஷ்|பணம்|காசு)\S* (?:ரெடியா|கையில|கைல) இல்ல\S*|ஏடிஎம்.{0,30}(?:வேலை செய்யல|இல்ல)|\b(?:did(?:n'?t| not) have|no|not enough|without|don'?t have|short of|ran out of)\s+(?:any\s+|enough\s+|the\s+)?(?:cash|change|money)\b|\bcash (?:nahi|nhi|nai|khatam|kam|illa|illai)|नकद नहीं|कैश नहीं|पैसे नहीं|(?:கேஷ்|பணம்|காசு|சில்லறை) (?:இல்ல|இல்லை|இருக்கல)", re.I)

NOT_ORDERED = re.compile(
    r"\b(?:never|didn'?t|did not|dint|havent|haven'?t|have not|not)\s+(?:even\s+|placed?\s+|place\s+)?(?:order\w*|(?:any|this|an|the|such)\s+order|bought|buy|purchased?)|\bno(?:t| one)?\s+(?:such\s+|my\s+)?order(?:ed)?\s*(?:from me|this|placed|by me|mine)?\b(?<!no order)|\bnot (?:my|mine)\b(?:\s+(?:order|parcel))?|\bwrong (?:person|customer|number)\b|\bwithout ordering\b|\bwho ordered this\b"
    r"|\border\s+(?:kiy[ae]|diya|kara)\s+(?:hi\s+|to\s+|toh\s+)?(?:nahi|nhi|nai|nahin)|\border\s+(?:hi\s+|to\s+|toh\s+|kabhi\s+)?(?:nahi|nhi|nai|nahin)\s+(?:kiy[ae]|kara|kia|diya|kari)|\b(?:nahi|nhi|nai|nahin)\s+(?:kiya|kia|mangwaya|mangaya|mangvaya|manga)\b|\b(?:mangwaya|mangaya|mangvaya)\s+(?:hi\s+)?(?:nahi|nhi|nai)|\bkoi order (?:nahi|nhi)|\bye (?:mera|hamara) (?:order |parcel )?(?:nahi|nhi)|\bmera (?:order |parcel )?(?:nahi|nhi) hai"
    r"|(?:ऑर्डर|आर्डर) (?:किया|दिया) (?:ही |तो )?(?:नहीं|नही)|(?:ऑर्डर|आर्डर|ऑर्डर) (?:ही |तो |कभी |मैंने )*(?:नहीं|नही) (?:किया|दिया|की)|(?:नहीं|नही) (?:मंगाया|मँगाया|मंगवाया|मँगवाया|मांगा|किया यह|ऑर्डर)|(?:मंगाया|मँगाया|मंगवाया|मँगवाया) (?:ही )?(?:नहीं|नही)|कोई ऑर्डर नहीं|(?:मेरा|हमारा) (?:ऑर्डर |पार्सल )?नहीं है"
    r"|ஆர்டர்(?:ே|ஏ|-ஏ)?\s*(?:எதுவும் |எதுவுமே |இதை |நான் |ஒன்னும் )*(?:செய்யவில்லை|செய்யவே இல்லை|செய்யல|பண்ணல|பண்ணலை|பண்ணவில்லை|பண்ணவே இல்ல|பண்ணவேயில்ல|போடல|போடலை|போடவில்லை|போடவே இல்ல|கொடுக்கல|குடுக்கல)|(?:எங்களோட|என்னோட|எங்க|என்) (?:ஆர்டர்|பார்சல்) (?:இல்ல|இல்லை|கிடையாது)|நான் (?:வாங்கல|வாங்கவே இல்ல)"
    r"|\border\w*\s+(?:\w+\s+)?(?:pannala\w*|pannave\s?\w*|podala\w*|podave\s?\w*|seiyala|panlai|panala)",
    re.I,
)
REFUSE = re.compile(
    r"\b(?:do(?: not|n'?t)|dont|no longer|not|never)\s+(?:really\s+|actually\s+)?(?:want|wnt|need|require|interested|needed|wanted|required|accept)\b(?!\s+(?:to (?!take|accept|receive|buy|keep|have)|it (?:today|tomorrow|now|in the)|any (?:more )?(?:messages|msgs)))|\bnot interested\b|\bcancel(?:led|lation)?\b|\breturn (?:it|this|the|kar\w*|krdo|kr do|my order|order|parcel|to|please|pls)\b|\breturn\W*$"
    r"|\b(?:send|take|ship|give)\s+(?:\w+\s+){0,2}?back\b|\b(?:not|won't|don't|rather not)\s+(?:be\s+|going to\s+)?(?:tak(?:e|ing)|accept(?:ing)?|keep(?:ing)?)\b(?! (?:it )?(?:today|tomorrow|now))|\b(?:skip|pass on) this\b|\bno use\b|\brejected\b|\bno such person\b|\bnot for (?:me|us)\b|\bby mistake\b(?=.*\border)|\border.{0,20}\bby mistake\b|\bchanged my mind\b|\brefus\w*\b|\bwon'?t (?:take|accept)\b|\bwill not (?:take|accept)\b|\bno need\b(?! to (?:call|worry|change))|\b(?:bought|got|purchased) (?:it |one )?(?:from |some)?(?:somewhere|elsewhere|another|other|locally|nearby|offline)"
    r"|\b(?:nahi|nhi|nai|nahin|nehi)\s+(?:chahiye|chaiye|chahie|chahye|chiye|lena|leni|lunga|lungi|loonga|lenge|chaahiye|chaheye|mangta)\b|\b(?:chahiye|lena|lunga|lungi)\s+(?:hi\s+)?(?:nahi|nhi|nai|nahin)\b|\b(?:wapa?s|vapa?s|waapas|wapis|vapis)\s*(?:le\w*|bhej\w*|kar\w*|kr\w*|ja\w*|bhijwa\w*|de\w*|lo)?|\breturn\s+(?:kar|kr|bhej)\w*"
    r"|\brehne (?:do|dijiye|de)\b(?!.*\bcash)|\bnahi (?:rakhna|rakhenge|karunga accept)|\b(?:accept|interest|use|kaam ka) nahi\b|\bplan change\b|\blauta\w*|\breturn wala\b|\bmood nahi\b|\bmat (?:bhej\w*|la\w*|laana|aana)\b(?!\s+(?:aaj|kal|subah|shaam))|\bzarurat (?:hi )?nahi|\b(?:dukaan|dukan|market|shop|bazaar|kahin aur|doosri jagah|dusri jagah) se (?:hi )?(?:le|kharid|khareed)\w*|\bmann? badal|\braddh?\s+kar\w*|\border hata\w*"
    r"|(?:नहीं|नही) (?:चाहिए|चाहिये|लेना|लेनी|लूँगा|लूंगा|लूँगी|लूंगी|लेंगे|चाहता|चाहती)|(?:चाहिए|लेना) (?:ही )?नहीं|(?:नहीं|नही) (?:रखना|रखूँगा|रखूंगा|रखेंगे|स्वीकार)|स्वीकार नहीं|(?:किसी )?काम का नहीं|रहने (?:दो|दीजिए|दीजिये)|निरस्त|वापस|वापिस|लौटा|रद्द|कैंसल|कैंसिल|कैन्सल|रिटर्न|मत (?:भेज|ला)|ज़?रूरत (?:ही )?नहीं|जरूरत (?:ही )?नहीं|(?:दुकान|बाज़ार|बाजार|कहीं और|दूसरी जगह) से (?:ही )?(?:ले|खरीद|ख़रीद)|मन बदल|इच्छा नहीं"
    r"|வேண்டாம்|வேணாம்|வேண்டா|வேணா(?![\u0B80-\u0BFF])|தேவையில்ல\S*|தேவை இல்ல|தேவைப்படல|திருப்பி|திரும்ப (?:அனுப்பு|எடுத்து|கொண்டு)|ரத்து|கேன்சல்|கேன்ஸல்|ரிட்டர்ன்|ரிடர்ன்|வாபஸ்|மனசு மாறி|தேவைப்படாது|தேவை இல்லை|(?:வேற|வேறு) (?:கடை|இடத்)\S*|கடைல\S* வாங்கி(?:ட்ட|யா)|விருப்பம் இல்ல|விருப்பமில்ல|வாங்க மாட்டே|ஏத்துக்க மாட்டே|எடுத்துக்க மாட்டே|யூஸ் இல்ல|வாங்க விரும்பல"
    r"|\b(?:venam|vendam|venda|venaam|vendaam|thevai\s?illa\w*|thiruppi|thirupi|thirumba)\b",
    re.I,
)
# Things that contain a refusal word but are not a refusal.
NOT_REFUSAL = re.compile(
    r"\b(?:wapa?s|vapa?s|return)\s+(?:(?:chal|le|aa)\w*\s+)?(?:gay\w*|gya|ho ga\w*)\b|(?:वापस|रिटर्न)\s+(?:(?:चल|ले|आ)\S*\s+)?(?:गय\S*|गई|हो गया)|திரும்பி? (?:போய|போன|வந்த)\S*|"  # what the courier did last time
    r"\brakh (?:leta|leti|lunga|lungi|lete|lenge)\b|रख (?:लेता|लेती|लूँगा|लूंगा|लूँगी|लेंगे)|"
    r"\bcancel (?:the |my )?return\b|\breturn cancel\b|"
    r"\b(?:never|didn'?t|did not|not|haven'?t)\s+(?:\w+\s+)?refus\w*|\b(?:mana|refuse)\s+(?:hi )?nahi\s+ki\w+|(?:मना|रिफ्यूज़?) (?:ही )?नहीं कि\S*"
    r"|\b(?:don'?t|do not|dont|never|please don'?t)\s+(?:\w+\s+)?(?:cancel|return|send (?:it )?back|rto)\w*(?:\s+(?:it|this|my order|the order|order))?|\b(?:cancel|return|wapa?s|vapa?s)\s+(?:mat|na|nahi|nhi|not)\s*(?:kar\w*|kr\w*|bhej\w*|le\w*|chahiye|karna)?|\bnot cancel\w*|\bmat (?:cancel|return)\s*kar\w*"
    r"|(?:रद्द|कैंसल|कैंसिल|वापस|रिटर्न) (?:मत|न|ना|नहीं)\s*(?:कर|भेज|ले|करना|करें)?\S*|(?:ரத்து|கேன்சல்|ரிட்டர்ன்|திருப்பி)\s*(?:அனுப்ப|பண்ண|செய்ய)?\s*(?:வேண்டாம்|வேணாம்|ாதீங்க|பண்ணாதீங்க|செய்யாதீங்க|செய்யாதீர்கள்|அனுப்பாதீங்க|அனுப்பாதீர்கள்)|cancel panna\s?(?:venam|dhinga|dheenga)",
    re.I,
)
WANT = re.compile(
    r"\b(?:i |we |still |do |yes )*(?:want|need)\s+(?:it|this|the|my|that)\b|\b(?:please |pls |plz )?(?:deliver|send|bring|redeliver|re-?attempt|reschedule|resend|come|dispatch)\b|\bi'?ll take it\b|\bwill (?:take|accept|collect|receive)\b|\b(?:try|attempt) again\b"
    r"|\b(?:chahiye|chaiye|chahie|chahye)\b|\b(?:bhej|bhijwa|bhejwa)\s?(?:o|do|dena|dijiye|dijiyega|de|na|iye|dejiye|wa\w*)?\b|\bbhej\w*\b|\b(?:aa|le|la|de)\s+(?:jao|jana|jaiye|aao|aana|do|dena|jaana|ao)\b|\baa?na\b|\baao\b|\baaiye\b|\blao\b|\blana\b|\ble (?:lunga|lungi|loonga|lenge|leta|leti)\b|\b(?:delivery|deliver) kar\w*|\bdila\w*"
    r"|चाहिए|चाहिये|भेज(?!ा है)(?!ी है)|भिजवा|आ जाइए|आ जाओ|आ जाना|आइए|आइएगा|आना|ले (?:लूँगा|लूंगा|लूँगी|लूंगी|लेंगे|आइए|आओ|आना)|लाइए|ला (?:दीजिए|दो)|डिलीवर|डिलिवर|दे (?:दीजिए|दो|जाइए|जाओ)|पहुँचा|पहुंचा"
    r"|வேண்டும்|வேணும்|தேவை(?!யி|ப்| இ|யே)|அனுப்பு|அனுப்பி|வாங்க(?![\u0B80-\u0BFF])|வாருங்கள்|கொண்டு வா|கொண்டுவா|கொடுங்க|குடுங்க|வரலாம்|வரச்|வர சொல்|வாங்கிக்கு?|வாங்கிக்கிறேன்|வாங்கிக்குறேன்|டெலிவரி (?:பண்ண|செய்|குடு|கொடு)|வரட்டும்|எடுத்துட்டு வா"
    r"|\b(?:venum|vendum|anup+unga|anup+ungal|vaanga|varalam|kudunga|kondu\s?va\w*|eduthukuren|vaangi\w*)\b",
    re.I,
)
YES = re.compile(
    r"👍|👌|✅|✔|🆗|\b(?:yes|yess+|yeah|yea|yep|yup|yus|ya|yaa|y|ok|okay|okey|okk+|oky|k|kk|sure|correct|crct|crrct|right|perfect|fine|done|confirm(?:ed)?|absolutely|exactly|agreed|go ahead|proceed|sounds good|great|cool|good|works|alright|that'?s it|thats it|looks good|please do|do it|book it|all good)\b"
    r"|\b(?:haan+|han|hann|ha|haa+n?|hanji|haanji|ji|jee|theek|thik|theak|tik|teek|sahi|shi|bilkul|pakka|zaroor|jarur|chalega|chalegi|kar do|kardo|krdo|kr do|kar dijiye|kar dijie|kar de|ho jayega|manzoor|done hai|badhiya|accha|acha|achha)\b"
    r"|हाँ|हां|हा(?![\u0900-\u097F])|जी|ठीक|सही|करेक्ट|बिल्कुल|बिलकुल|ओके|ओक|पक्का|ज़रूर|जरूर|कर दो|कर दीजिए|कर दीजिये|चलेगा|कन्फर्म|कंफर्म|मंजूर|मंज़ूर|हो जाएगा|अच्छा|यस|डन"
    r"|ஆம்|ஆமா|ஆமாம்|சரி|ஓகே|ஓக்கே|கண்டிப்பா|கன்ஃபார்ம்|கன்பார்ம்|சரிதான்|கரெக்ட|யெஸ்|எஸ்|உறுதி|மாத்துங்க|பண்ணுங்க|செய்யுங்க|செய்யுங்கள்|பண்ணிடுங்க|நல்லது|டன்|உறுதி"
    r"|\b(?:aama+(?:nga)?|aamaa+|aamam|amam|seri|sari|saringa|sarida|kandippa|panunga|pannunga|pannidunga)\b",
    re.I,
)
NO = re.compile(
    r"\b(?:no|nope|nah|naa|not|wrong|incorrect|wait|hold on|change|nahi|nhi|nai|nahin|galat|ruko|illa|illai|ille|thappu|maathunga)\b(?! problem| issues?| worries)|नहीं|नही|गलत|ग़लत|(?<!\S)मत(?!\S)|रुको|रुकिए|बदल|இல்லை|இல்ல|தவறு|தப்பு|மாத்து|மாற்று|வேற",
    re.I,
)
GREETING = re.compile(r"^\W*(?:hi+|hello+|hey+|hlo|helo|namaste|namaskar|vanakkam|good (?:morning|evening|afternoon)|नमस्ते|नमस्कार|हैलो|हेलो|வணக்கம்|ஹலோ|ஹாய்)\W*(?:sir|madam|ji|bhai|bhaiya)?\W*$", re.I)
THANKS = re.compile(r"\b(?:thanks?|thank you|thx|ty|dhanyavaa?d|shukriya|nandri)\b|धन्यवाद|शुक्रिया|थैंक|நன்றி|தேங்க்ஸ்|🙏", re.I)
CALL_FIRST = re.compile(
    r"\b(?:(?:ask|tell) (?:him|them|the \w+|your \w+) to )?(?:give (?:me )?a )?call (?:me )?(?:before(?: (?:coming|you come|delivery|delivering|arriving|reaching))?|when|once|b4|on reaching|first)|\bcall kar(?:ke|na|ke hi|dena)?\s*(?:aana|aane|pehle)|\b(?:aane|aane se|pahunch\w*) (?:se )?pehle (?:ek )?(?:baar )?(?:call|phone)|\bpehle (?:call|phone)|(?:कॉल|फोन|फ़ोन) कर(?:के|ना|ें|िए|िएगा) (?:आना|आइए|पहले)|(?:आने|पहुँचने|पहुंचने) से पहले (?:एक )?(?:बार )?(?:कॉल|फोन|फ़ोन)(?: कर\S*)?(?: (?:लेना|देना|लीजिए|दीजिए|लीजिएगा|दीजिएगा|लें|दें))?|पहले (?:कॉल|फोन|फ़ोन)"
    r"|(?:வர்றதுக்கு|வரதுக்கு|வருவதற்கு|வரும்) (?:முன்னாடி|முன்|முன்பு) (?:ஒரு )?(?:கால்|போன்|ஃபோன்)|(?:கால்|போன்|ஃபோன்) பண்ணிட்டு",
    re.I,
)


# A plain request to return, as opposed to "cancel it" or "not interested"
RETURN_WORD = re.compile(r"\b(?:return\w*|wapas|lauta\w*|(?:send|take|ship)\s+(?:\w+\s+){0,2}?back|thiruppi|thirupi)\b|वापस|वापिस|रिटर्न|लौटा|திருப்பி|ரிட்டர்ன்|திரும்ப", re.I)
# Fair questions whose answer we do not know. Better to say so than to invent a courier policy.
ASK_TEAM = re.compile(
    r"\botp\b|\bopen (?:the )?(?:box|parcel)\b|\b(?:check|dekh|open|khol)\w*\b.{0,25}\bbefore (?:pay|accept)\w*|\bopen box\b|\bkhol ?(?:kar|ke)\b|\b(?:neighbou?r|padosi|pados|security|guard|watchman|reception)\b.{0,25}(?:\?|\b(?:de|dena|do|leave|give|keep|rakh|collect|receive)\w*)|\b(?:leave|give|keep|hand)\b.{0,20}\b(?:neighbou?r|security|guard|watchman|reception)\b|\b(?:exchange|warranty|invoice)\b|\b(?:courier|delivery)\s?(?:boy|guy|person|wale)?\s*(?:ka )?(?:number|phone)\b"
    r"|ओटीपी|खोल ?कर|पड़ोसी|गार्ड को|ஓடிபி|பக்கத்து வீட்|செக்யூரிட்டி|பிரிச்சு|திறந்து", re.I)
NO_LANDMARK = re.compile(r"\b(?:no|not any|koi|there is no|don'?t have)\b.{0,20}\b(?:landmark|nahi)\b|\blandmark (?:nahi|illa\w*)|लैंडमार्क (?:तो )?नहीं|कोई .{0,15}नहीं|(?:லேண்ட்\S*|அடையாளம்)\s*(?:எதுவும் )?இல்ல|^\W*(?:nothing|none|nil)\W*$", re.I)
# A day word inside one of these is not about the parcel.
OFF_TOPIC = re.compile(
    r"\b(?:rain|traffic|weather|match|cricket|ipl|score|movie|film|news|election|holiday|train|flight|joke|recipe|bitcoin|stock|song|mausam|baarish|barish|bill gates|president|prime minister)\b|मौसम|बारिश|मैच|फिल्म|छुट्टी|மழை|மேட்ச்|படம்|வானிலை|கிரிக்கெட்", re.I)
_HOUR = "(?:" + "|".join([r"\d{1,2}(?:[:.]\d\d)?", *map(re.escape, sorted(set(schedule.NUMBER_WORDS) - {"do", "che", "sat"}, key=len, reverse=True))]) + ")"
_CLOCK_WISH = re.compile(
    rf"\b(?:only )?(?:after|before|by|post|till|until)\s+{_HOUR}\s*(?:am|pm|o'?clock)?\b|\b{_HOUR}\s*(?:am|pm|baje)?\s+(?:ke baad|se pehle|ke pehle|baad|pehle|tak)\b"
    rf"|{_HOUR}\s*(?:बजे)?\s*(?:के बाद|से पहले|तक)|{_HOUR}\s*மணிக்கு\s*(?:மேல்?|முன்\S*|பிறகு|அப்புறம்)", re.I)

# Collapse common spelling variants first, so each pattern above needs only one of them.
_SPELLINGS = [
    (words(r"nhi|nai|nahin|nehi|nahii+|nahee|naheen"), "nahi"),
    (words(r"chaiye|chahie|chahye|chiye|chaheye|chaahiye|chahiy|chaie|chahiyee"), "chahiye"),
    (words(r"zaroorat|jarurat|jaroorat|zarurt|jrurat|zaruurat|zrurat"), "zarurat"),
    (words(r"msgs?|mssgs?|mesg|messg|mesages?|massages?|mesej"), "message"),
    (words(r"dont|donot|dnt|do nt"), "don't"),
    (words(r"u"), "you"),
    (words(r"mt"), "mat"), (words(r"thk|thek|thik|theek+|theak"), "theek"), (words(r"hn+|haa+n?|hann?"), "haan"), (words(r"hnji|hanji"), "haanji"),
    (words(r"nikaal\w*|nikalo|nikaldo"), "nikal"), (re.compile("बन्द"), "बंद"),
    (words(r"wensday|wedn?sday|wednsday|wedensday"), "wednesday"), (words(r"thrusday|thurday|thursady|thusday"), "thursday"),
    (words(r"tuseday|tusday|teusday"), "tuesday"), (words(r"firday|frday"), "friday"), (words(r"satarday|saterday"), "saturday"),
    (words(r"aftrnoon|afternon|afternoo?n|aftrnon"), "afternoon"), (words(r"evng|evenig|evning|eveing|evenng"), "evening"),
    (re.compile(r"(?<!\S)साम(?!\S)"), "शाम"), (re.compile(r"(?<!\S)(?:सुबेरे|सुभह|सवेरे)(?!\S)"), "सुबह"), (re.compile(r"(?<!\S)परसो(?!\S)"), "परसों"),
    (words(r"wapis|vapas|vapis|waapas|wapass"), "wapas"),
]


def normalise(text):
    for pattern, standard in _SPELLINGS:
        text = pattern.sub(standard, text)
    return text


class Signals:
    """Everything one message told us."""

    def __init__(self, raw, asked=""):
        text = self.text = normalise(raw)
        self.stop = wants_to_stop(raw)
        self.abuse = bool(ABUSE.search(text))
        self.who = bool(WHO.search(text))
        self.which = bool(WHICH_ORDER.search(text))
        self.how_much = bool(HOW_MUCH.search(HOW_LONG.sub(" ", text)))
        self.when_q = bool(WHEN.search(text) or HOW_LONG.search(text))
        self.human = bool(HUMAN.search(text))
        self.refund = bool(REFUND.search(text))
        self.discount = bool(DISCOUNT.search(text) or BARGAIN.search(text)) or self.refund
        self.already_paid = bool(ALREADY_PAID.search(text))
        self.already_got = bool(ALREADY_GOT.search(text))
        self.no_attempt = bool(NO_ATTEMPT.search(text))
        self.not_ordered = bool(NOT_ORDERED.search(text))
        self.keep_cash = bool(KEEP_CASH.search(text))
        self.no_cash = bool(NO_CASH.search(text))
        self.pay_online = bool(PAY_ONLINE.search(text)) and not self.not_ordered and not re.search(
            r"\b(?:not|no|don'?t want to|can'?t|cannot|won'?t)\s+(?:do\s+|pay\s+|use\s+)?(?:pay\s+)?(?:online|upi|gpay|prepaid)|\bonline\s+(?:payment\s+)?(?:nahi|nhi|mat|not|venam|vendam)|ऑनलाइन (?:नहीं|मत)|ஆன்லைன்(?:ல)? (?:வேண்டாம்|முடியாது|வேணாம்)",
            text, re.I)
        self.greeting = bool(GREETING.match(text))
        self.thanks = bool(THANKS.search(text))
        self.ask_team = bool(ASK_TEAM.search(text))
        self.wants_time_to_think = consent.is_waiting(text)
        self.yes = bool(YES.search(text))
        self.no = bool(NO.search(text))
        self.want = bool(WANT.search(text))
        self.wrong_address = bool(address.WRONG_ADDRESS.search(text))
        self.address_fine = bool(address.ADDRESS_IS_FINE.search(text)) and not self.wrong_address

        self.address = address.Address()
        collecting = asked in ("line1", "landmark", "pincode")
        no_digits = not re.search(r"\d|[०-९]|[௦-௯]", text)
        no_landmark = asked == "landmark" and NO_LANDMARK.search(text)
        chat_only = self.stop or no_landmark or (no_digits and consent.is_question(text) and not address.PLACE_NOUN.search(text)) or (no_digits and (self.refuse_raw(text) or self.discount or self.pay_online))
        marked = address.looks_like_address(raw) or ((collecting or asked == "correction") and address.names_landmark(raw))
        marked = marked or (asked == "correction" and address.is_correction(raw))
        if not chat_only and (marked or (collecting and not self._is_smalltalk(asked))):
            self.address = address.parse(raw, asked, bare=collecting and not marked)
        # A house number or a pincode must not be read as a time or a date.
        chat = text
        if self.address:
            for piece in (self.address.line1, self.address.landmark, self.address.pincode, self.address.bad_pincode):
                for part in filter(None, (p.strip() for p in piece.split(","))):
                    chat = chat.replace(part, " ")
        self.when = schedule.read(chat, time_asked=asked in ("day", "slot"))
        if OFF_TOPIC.search(chat) and not self.want:
            self.when = schedule.DayInfo()
        self.refuse = self.refuse_raw(chat)
        self.note, self.words_left = self._courier_note(chat)

    def _courier_note(self, chat):
        """(note for the courier in plain English, the message without it)."""
        notes = []
        if CALL_FIRST.search(chat):
            notes.append("Customer asks for a call before delivery")
            chat = CALL_FIRST.sub(" ", chat)
        wish = _CLOCK_WISH.search(chat)
        if wish and not self.address:
            if not self.when.outside:  # we tell them it is not possible, so the courier must not be asked for it
                notes.append(f"Customer said: {wish[0].strip()}")
            chat = _CLOCK_WISH.sub(" ", chat)
        return ". ".join(notes), chat

    @staticmethod
    def refuse_raw(text):
        """A refusal of the parcel, not of a day ("kal nahi chahiye"), a price or a cancellation."""
        text = NOT_REFUSAL.sub(" ", text)
        text = REFUND.sub(" ", text)
        for m in REFUSE.finditer(text):
            before = text[: m.start()].rstrip()
            about_a_day = any(p.search(before[-22:]) and re.search(p.pattern + r"\s*$", before, p.flags) for p in _TIME_WORDS)
            if not about_a_day:
                return True
        return False

    def _is_smalltalk(self, asked):
        """While we wait for an address field: is this an answer, or something else?"""
        bare = self.text.strip()
        if any((
            self.greeting, self.who, self.which, self.how_much, self.when_q, self.human, self.abuse, self.ask_team, self.thanks,
            self.want, self.no_attempt, self.wants_time_to_think, self.address_fine, self.wrong_address, consent.is_question(bare),
        )):
            return True
        if schedule.read(self.text) and not re.search(r"\d", bare):
            return True
        if asked == "pincode" and not re.search(r"\d|[०-९]|[௦-௯]", bare) and not address.spoken_digits(bare):
            return True
        if consent.is_bare_yes(bare) or consent.is_bare_no(bare):
            return True
        for filler in (YES, NO, THANKS):
            bare = filler.sub(" ", bare)
        return not re.search(r"[^\W_]", bare)  # only yes / no / thanks and punctuation

    @property
    def negated_refusal(self):
        return bool(NOT_REFUSAL.search(self.text))

    @property
    def is_empty(self):
        """Nothing understood: the only case where the LLM is asked."""
        flags = (
            self.stop, self.abuse, self.who, self.which, self.how_much, self.when_q, self.human, self.discount,
            self.already_paid, self.already_got, self.no_attempt, self.not_ordered, self.keep_cash, self.no_cash,
            self.pay_online, self.greeting, self.thanks, self.yes, self.no, self.want, self.wrong_address,
            self.address_fine, self.refuse, self.negated_refusal, self.ask_team, self.wants_time_to_think, self.note,
        )
        return not (any(flags) or self.address or self.when)


_TIME_WORDS = [p for _, p in schedule.DAYS] + list(schedule.SLOT_WORDS.values()) + [
    words(r"cash|cod|cash on delivery|online|upi|call|கேஷ்|கேஷ் ஆன் டெலிவரி|சிஓடி|ஆன்லைன்|कैश|नकद|सीओडी|कैश ऑन डिलीवरी")]
