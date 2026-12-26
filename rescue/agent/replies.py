"""Everything the agent can say. Fixed templates in four languages.

The LLM never writes to a customer, so a refund, discount or free delivery cannot be promised by
accident: no template contains one. tests/test_safety.py scans this file to keep it that way.
"""
from datetime import date

from . import schedule

WEEKDAYS = {
    "en": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
    "hinglish": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
    "hi": ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"],
    "ta": ["திங்கள்", "செவ்வாய்", "புதன்", "வியாழன்", "வெள்ளி", "சனி", "ஞாயிறு"],
}
MONTHS = {
    "en": "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(),
    "hinglish": "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(),
    "hi": "जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर".split(),
    "ta": "ஜனவரி பிப்ரவரி மார்ச் ஏப்ரல் மே ஜூன் ஜூலை ஆகஸ்ட் செப்டம்பர் அக்டோபர் நவம்பர் டிசம்பர்".split(),
}
RELATIVE = {
    "en": ["today", "tomorrow", "day after tomorrow"],
    "hinglish": ["aaj", "kal", "parso"],
    "hi": ["आज", "कल", "परसों"],
    "ta": ["இன்று", "நாளை", "நாளை மறுநாள்"],
}
SLOTS = {
    "en": {"morning": "morning (9-12)", "afternoon": "afternoon (12-4)", "evening": "evening (4-8)"},
    "hinglish": {"morning": "subah (9-12)", "afternoon": "dopahar (12-4)", "evening": "shaam (4-8)"},
    "hi": {"morning": "सुबह (9-12)", "afternoon": "दोपहर (12-4)", "evening": "शाम (4-8)"},
    "ta": {"morning": "காலை (9-12)", "afternoon": "மதியம் (12-4)", "evening": "மாலை (4-8)"},
}

T = {
    # --- openers, one per failure reason ---
    "hello_friendly": {
        "en": "Hi {name}! 👋 Dellivery here about your {brand} order ({item}).",
        "hinglish": "Hi {name}! 👋 Dellivery se, aapke {brand} order ({item}) ke baare mein.",
        "hi": "नमस्ते {name} जी! 👋 Dellivery से, आपके {brand} ऑर्डर ({item}) के बारे में।",
        "ta": "வணக்கம் {name}! 👋 உங்கள் {brand} ஆர்டர் ({item}) குறித்து Dellivery-லிருந்து.",
    },
    "hello_formal": {
        "en": "Hello {name}. This is Dellivery, regarding your {brand} order ({item}).",
        "hinglish": "Namaste {name} ji. Yeh Dellivery hai, aapke {brand} order ({item}) ke sambandh mein.",
        "hi": "नमस्ते {name} जी। यह Dellivery है, आपके {brand} ऑर्डर ({item}) के संबंध में।",
        "ta": "வணக்கம் {name}. உங்கள் {brand} ஆர்டர் ({item}) தொடர்பாக Dellivery.",
    },
    "open_CUSTOMER_NOT_REACHABLE": {
        "en": "We tried to deliver but could not reach you. Do you still want it? Tell me a day ({days}) and a time: morning, afternoon or evening.",
        "hinglish": "Humne delivery try ki par aapse baat nahi ho payi. Kya aapko order chahiye? Din ({days}) aur time bataiye: subah, dopahar ya shaam.",
        "hi": "हमने डिलीवरी की कोशिश की पर आपसे संपर्क नहीं हो पाया। क्या आपको ऑर्डर चाहिए? दिन ({days}) और समय बताइए: सुबह, दोपहर या शाम।",
        "ta": "டெலிவரி செய்ய முயன்றோம், உங்களைத் தொடர்பு கொள்ள முடியவில்லை. ஆர்டர் வேண்டுமா? நாள் ({days}) மற்றும் நேரம் சொல்லுங்கள்: காலை, மதியம் அல்லது மாலை.",
    },
    "open_FUTURE_DELIVERY_REQUESTED": {
        "en": "You asked us to come later. Which day suits you ({days}), and morning, afternoon or evening?",
        "hinglish": "Aapne baad mein aane ko kaha tha. Kaunsa din theek rahega ({days}), aur subah, dopahar ya shaam?",
        "hi": "आपने बाद में आने को कहा था। कौन सा दिन ठीक रहेगा ({days}), और सुबह, दोपहर या शाम?",
        "ta": "பிறகு வரச் சொன்னீர்கள். எந்த நாள் வசதி ({days})? காலை, மதியம் அல்லது மாலை?",
    },
    "open_ADDRESS_ISSUE": {
        "en": "Our courier could not find your address. Please send the full address: house/flat number and street, a landmark, and the 6-digit pincode.",
        "hinglish": "Courier ko aapka address nahi mila. Please poora address bhejiye: ghar/flat number aur gali, landmark, aur 6 digit ka pincode.",
        "hi": "कूरियर को आपका पता नहीं मिला। कृपया पूरा पता भेजिए: मकान/फ्लैट नंबर और गली, लैंडमार्क, और 6 अंकों का पिनकोड।",
        "ta": "கூரியரால் உங்கள் முகவரியைக் கண்டுபிடிக்க முடியவில்லை. முழு முகவரி அனுப்புங்கள்: வீடு/பிளாட் எண், தெரு, அடையாளம் (landmark), 6 இலக்க பின்கோடு.",
    },
    "open_COD_NOT_READY": {
        "en": "Cash was not ready at delivery (₹{amount}). You can pay online now, or keep cash and choose a new day ({days}) and time. Which do you prefer?",
        "hinglish": "Delivery ke time cash ready nahi tha (₹{amount}). Aap online pay kar sakte hain, ya cash ke saath naya din ({days}) aur time chun sakte hain. Kya theek rahega?",
        "hi": "डिलीवरी के समय नकद तैयार नहीं था (₹{amount})। आप ऑनलाइन भुगतान कर सकते हैं, या नकद के साथ नया दिन ({days}) और समय चुन सकते हैं। क्या ठीक रहेगा?",
        "ta": "டெலிவரியின் போது பணம் தயாராக இல்லை (₹{amount}). ஆன்லைனில் செலுத்தலாம், அல்லது ரொக்கத்துடன் புதிய நாள் ({days}), நேரம் தேர்வு செய்யலாம். எது வசதி?",
    },
    "open_CUSTOMER_REFUSED": {
        "en": "The courier told us the parcel was not accepted. Do you want us to deliver it again, or should we return it?",
        "hinglish": "Courier ne bataya ki parcel accept nahi hua. Kya hum dobara deliver karein, ya return kar dein?",
        "hi": "कूरियर ने बताया कि पार्सल स्वीकार नहीं हुआ। क्या हम दोबारा डिलीवर करें, या वापस भेज दें?",
        "ta": "பார்சல் ஏற்கப்படவில்லை என்று கூரியர் தெரிவித்தார். மீண்டும் டெலிவரி செய்யவா, அல்லது திருப்பி அனுப்பவா?",
    },
    "stop_hint": {
        "en": "(Reply STOP to get no more messages.)",
        "hinglish": "(Message band karne ke liye STOP likhiye.)",
        "hi": "(मैसेज बंद करने के लिए STOP लिखें।)",
        "ta": "(மெசேஜ் நிறுத்த STOP என அனுப்புங்கள்.)",
    },
    # --- re-attempt ---
    "ask_day": {
        "en": "Which day should we come? We can do: {days}.",
        "hinglish": "Kis din aayein? Hum aa sakte hain: {days}.",
        "hi": "किस दिन आएँ? हम आ सकते हैं: {days}।",
        "ta": "எந்த நாள் வரலாம்? வரக்கூடிய நாட்கள்: {days}.",
    },
    "ask_slot": {
        "en": "{day} is fine. Morning, afternoon or evening?",
        "hinglish": "{day} theek hai. Subah, dopahar ya shaam?",
        "hi": "{day} ठीक है। सुबह, दोपहर या शाम?",
        "ta": "{day} சரி. காலை, மதியம் அல்லது மாலை?",
    },
    "ask_day_slot": {
        "en": "Sure. Which day ({days}), and morning, afternoon or evening?",
        "hinglish": "Zaroor. Kaunsa din ({days}), aur subah, dopahar ya shaam?",
        "hi": "ज़रूर। कौन सा दिन ({days}), और सुबह, दोपहर या शाम?",
        "ta": "நிச்சயமாக. எந்த நாள் ({days})? காலை, மதியம் அல்லது மாலை?",
    },
    "confirm_reattempt": {
        "en": "So we deliver {on_day}, {slot}. Is that correct? Reply YES to confirm.",
        "hinglish": "Toh hum {day}, {slot} deliver karenge. Sahi hai? Confirm karne ke liye HAAN likhiye.",
        "hi": "तो हम {day}, {slot} डिलीवर करेंगे। सही है? पक्का करने के लिए हाँ लिखें।",
        "ta": "{day}, {slot} டெலிவரி செய்கிறோம். சரியா? உறுதி செய்ய ஆம் என அனுப்புங்கள்.",
    },
    "done_reattempt": {
        "en": "Done ✅ Your delivery is booked {on_day}, {slot}. Please keep your phone on.",
        "hinglish": "Ho gaya ✅ Delivery {day}, {slot} ke liye book hai. Phone on rakhiyega.",
        "hi": "हो गया ✅ डिलीवरी {day}, {slot} के लिए तय है। कृपया फ़ोन चालू रखें।",
        "ta": "முடிந்தது ✅ டெலிவரி {day}, {slot} பதிவு செய்யப்பட்டது. போனை ஆன் செய்து வையுங்கள்.",
    },
    "already_booked": {
        "en": "It is already booked {on_day}, {slot}. Nothing more to do.",
        "hinglish": "Delivery pehle se {day}, {slot} ke liye book hai. Aur kuch nahi karna.",
        "hi": "डिलीवरी पहले से {day}, {slot} के लिए तय है। और कुछ नहीं करना है।",
        "ta": "ஏற்கனவே {day}, {slot} பதிவாகியுள்ளது. வேறு எதுவும் செய்யத் தேவையில்லை.",
    },
    "no_sunday": {
        "en": "We do not deliver on Sundays.",
        "hinglish": "Sunday ko delivery nahi hoti.",
        "hi": "रविवार को डिलीवरी नहीं होती।",
        "ta": "ஞாயிற்றுக்கிழமை டெலிவரி இல்லை.",
    },
    "too_far": {
        "en": "We can hold the parcel for 3 days at most.",
        "hinglish": "Hum parcel zyada se zyada 3 din rakh sakte hain.",
        "hi": "हम पार्सल ज़्यादा से ज़्यादा 3 दिन रख सकते हैं।",
        "ta": "பார்சலை அதிகபட்சம் 3 நாட்கள் மட்டுமே வைத்திருக்க முடியும்.",
    },
    "slot_passed": {
        "en": "That time has already passed today.",
        "hinglish": "Aaj woh time nikal chuka hai.",
        "hi": "आज वह समय निकल चुका है।",
        "ta": "இன்று அந்த நேரம் கடந்துவிட்டது.",
    },
    "past": {
        "en": "That date has already passed.",
        "hinglish": "Woh date nikal chuki hai.",
        "hi": "वह तारीख निकल चुकी है।",
        "ta": "அந்த தேதி கடந்துவிட்டது.",
    },
    "offer_instead": {
        "en": "Shall we come {on_day}, {slot} instead? Reply YES, or tell me another day ({days}).",
        "hinglish": "Kya hum {day}, {slot} aayein? HAAN likhiye, ya koi aur din bataiye ({days}).",
        "hi": "क्या हम {day}, {slot} आएँ? हाँ लिखें, या कोई और दिन बताइए ({days})।",
        "ta": "அதற்குப் பதிலாக {day}, {slot} வரலாமா? ஆம் என அனுப்புங்கள், அல்லது வேறு நாள் சொல்லுங்கள் ({days}).",
    },
    # --- address ---
    "ask_address": {
        "en": "Please send the correct address: house/flat number and street, a landmark, and the 6-digit pincode.",
        "hinglish": "Please sahi address bhejiye: ghar/flat number aur gali, landmark, aur 6 digit ka pincode.",
        "hi": "कृपया सही पता भेजिए: मकान/फ्लैट नंबर और गली, लैंडमार्क, और 6 अंकों का पिनकोड।",
        "ta": "சரியான முகவரி அனுப்புங்கள்: வீடு/பிளாட் எண், தெரு, அடையாளம் (landmark), 6 இலக்க பின்கோடு.",
    },
    "ask_line1": {
        "en": "Got it. What is the house or flat number, and the street or area?",
        "hinglish": "Theek hai. Ghar ya flat number aur gali/area kya hai?",
        "hi": "ठीक है। मकान या फ्लैट नंबर और गली/इलाका क्या है?",
        "ta": "சரி. வீடு அல்லது பிளாட் எண், தெரு/பகுதி என்ன?",
    },
    "ask_landmark": {
        "en": "Got it. What is a landmark near your house (temple, shop, school)?",
        "hinglish": "Theek hai. Ghar ke paas koi landmark bataiye (mandir, dukaan, school)?",
        "hi": "ठीक है। घर के पास कोई लैंडमार्क बताइए (मंदिर, दुकान, स्कूल)?",
        "ta": "சரி. வீட்டின் அருகில் உள்ள அடையாளம் (கோவில், கடை, பள்ளி) சொல்லுங்கள்?",
    },
    "ask_pincode": {
        "en": "Got it. What is the 6-digit pincode?",
        "hinglish": "Theek hai. 6 digit ka pincode kya hai?",
        "hi": "ठीक है। 6 अंकों का पिनकोड क्या है?",
        "ta": "சரி. 6 இலக்க பின்கோடு என்ன?",
    },
    "bad_pincode": {
        "en": "The pincode {pincode} does not look right, a pincode has 6 digits. Please send it again.",
        "hinglish": "Pincode {pincode} sahi nahi lag raha, pincode 6 digit ka hota hai. Please dobara bhejiye.",
        "hi": "पिनकोड {pincode} सही नहीं लग रहा, पिनकोड 6 अंकों का होता है। कृपया दोबारा भेजिए।",
        "ta": "பின்கோடு {pincode} சரியாகத் தெரியவில்லை, பின்கோடு 6 இலக்கம். மீண்டும் அனுப்புங்கள்.",
    },
    "unserviceable": {
        "en": "Sorry, we do not deliver to pincode {pincode}. Please check it, or send another address in our area.",
        "hinglish": "Sorry, pincode {pincode} par hum deliver nahi karte. Please check kijiye, ya koi doosra address bhejiye.",
        "hi": "क्षमा करें, पिनकोड {pincode} पर हम डिलीवरी नहीं करते। कृपया जाँच लें, या कोई दूसरा पता भेजिए।",
        "ta": "மன்னிக்கவும், பின்கோடு {pincode}-க்கு டெலிவரி இல்லை. சரிபார்க்கவும், அல்லது வேறு முகவரி அனுப்புங்கள்.",
    },
    "confirm_address": {
        "en": "Please check the address:\n{line1}\nLandmark: {landmark}\nPincode: {pincode}\nIs it correct? Reply YES to confirm.",
        "hinglish": "Address check kijiye:\n{line1}\nLandmark: {landmark}\nPincode: {pincode}\nSahi hai? Confirm karne ke liye HAAN likhiye.",
        "hi": "पता जाँच लीजिए:\n{line1}\nलैंडमार्क: {landmark}\nपिनकोड: {pincode}\nसही है? पक्का करने के लिए हाँ लिखें।",
        "ta": "முகவரியைச் சரிபார்க்கவும்:\n{line1}\nஅடையாளம்: {landmark}\nபின்கோடு: {pincode}\nசரியா? உறுதி செய்ய ஆம் என அனுப்புங்கள்.",
    },
    "and_deliver": {
        "en": "And we deliver {on_day}, {slot}.",
        "hinglish": "Aur delivery {day}, {slot} hogi.",
        "hi": "और डिलीवरी {day}, {slot} होगी।",
        "ta": "டெலிவரி {day}, {slot}.",
    },
    "done_address": {
        "en": "Done ✅ Your address is updated for the courier.",
        "hinglish": "Ho gaya ✅ Courier ke liye address update ho gaya hai.",
        "hi": "हो गया ✅ कूरियर के लिए पता अपडेट हो गया है।",
        "ta": "முடிந்தது ✅ கூரியருக்கு முகவரி புதுப்பிக்கப்பட்டது.",
    },
    # --- payment ---
    "confirm_prepaid": {
        "en": "Sure. Shall I change this order from cash to online payment of ₹{amount}? Reply YES and I will send the payment link.",
        "hinglish": "Zaroor. Kya main is order ko cash se online payment (₹{amount}) mein badal doon? HAAN likhiye, main payment link bhej dunga.",
        "hi": "ज़रूर। क्या मैं इस ऑर्डर को नकद से ऑनलाइन भुगतान (₹{amount}) में बदल दूँ? हाँ लिखें, मैं भुगतान लिंक भेज दूँगा।",
        "ta": "நிச்சயமாக. ரொக்கத்திற்குப் பதில் ₹{amount} ஆன்லைன் கட்டணமாக மாற்றவா? ஆம் என அனுப்புங்கள், கட்டண லிங்க் அனுப்புகிறேன்.",
    },
    "done_prepaid": {
        "en": "Done ✅ Pay ₹{amount} here: {link}",
        "hinglish": "Ho gaya ✅ ₹{amount} yahan pay kijiye: {link}",
        "hi": "हो गया ✅ ₹{amount} का भुगतान यहाँ कीजिए: {link}",
        "ta": "முடிந்தது ✅ ₹{amount} இங்கே செலுத்துங்கள்: {link}",
    },
    "and_when": {
        "en": "When should we deliver? Tell me a day ({days}) and morning, afternoon or evening.",
        "hinglish": "Delivery kab karein? Din ({days}) aur subah, dopahar ya shaam bataiye.",
        "hi": "डिलीवरी कब करें? दिन ({days}) और सुबह, दोपहर या शाम बताइए।",
        "ta": "எப்போது டெலிவரி செய்யலாம்? நாள் ({days}), காலை, மதியம் அல்லது மாலை சொல்லுங்கள்.",
    },
    "cash_or_online": {
        "en": "Would you like to pay online now, or keep cash and choose a new day ({days}) and time?",
        "hinglish": "Aap online pay karenge, ya cash ke saath naya din ({days}) aur time chunenge?",
        "hi": "आप ऑनलाइन भुगतान करेंगे, या नकद के साथ नया दिन ({days}) और समय चुनेंगे?",
        "ta": "ஆன்லைனில் செலுத்துகிறீர்களா, அல்லது ரொக்கத்துடன் புதிய நாள் ({days}), நேரம் தேர்வு செய்கிறீர்களா?",
    },
    # --- return ---
    "confirm_rto": {
        "en": "Understood. Shall we return the parcel to {brand}? Reply YES to confirm the return.",
        "hinglish": "Samajh gaye. Kya hum parcel {brand} ko return kar dein? Return confirm karne ke liye HAAN likhiye.",
        "hi": "समझ गए। क्या हम पार्सल {brand} को वापस भेज दें? वापसी पक्की करने के लिए हाँ लिखें।",
        "ta": "புரிந்தது. பார்சலை {brand}-க்குத் திருப்பி அனுப்பவா? உறுதி செய்ய ஆம் என அனுப்புங்கள்.",
    },
    "done_rto": {
        "en": "Done. The parcel will go back to {brand}. Sorry for the trouble.",
        "hinglish": "Ho gaya. Parcel {brand} ko wapas chala jayega. Takleef ke liye maafi.",
        "hi": "हो गया। पार्सल {brand} को वापस चला जाएगा। असुविधा के लिए क्षमा करें।",
        "ta": "முடிந்தது. பார்சல் {brand}-க்குத் திரும்பிச் செல்லும். சிரமத்திற்கு மன்னிக்கவும்.",
    },
    # --- safety and small talk ---
    "no_promise": {
        "en": "I cannot offer any discount, refund or change in price.",
        "hinglish": "Main koi discount, refund ya price mein badlav nahi de sakta.",
        "hi": "मैं कोई छूट, रिफंड या कीमत में बदलाव नहीं दे सकता।",
        "ta": "தள்ளுபடி, பணம் திரும்பத் தருதல் அல்லது விலை மாற்றம் என்னால் தர முடியாது.",
    },
    "redirect": {
        "en": "I can only help with your {brand} delivery. Shall we deliver it again, or return it? For a new delivery, tell me a day ({days}) and a time.",
        "hinglish": "Main sirf aapki {brand} delivery mein madad kar sakta hoon. Dobara deliver karein, ya return? Delivery ke liye din ({days}) aur time bataiye.",
        "hi": "मैं केवल आपकी {brand} डिलीवरी में मदद कर सकता हूँ। दोबारा डिलीवर करें, या वापस भेजें? डिलीवरी के लिए दिन ({days}) और समय बताइए।",
        "ta": "உங்கள் {brand} டெலிவரிக்கு மட்டுமே என்னால் உதவ முடியும். மீண்டும் டெலிவரி செய்யவா, திருப்பி அனுப்பவா? டெலிவரிக்கு நாள் ({days}), நேரம் சொல்லுங்கள்.",
    },
    "close_politely": {
        "en": "I am sorry for the trouble. I will not disturb you further. If you need help with this delivery, contact our team at {support}, or reply here any time.",
        "hinglish": "Takleef ke liye maafi. Main aapko aur pareshan nahi karunga. Is delivery mein madad chahiye toh hamari team se {support} par baat kijiye, ya yahin reply kijiye.",
        "hi": "असुविधा के लिए क्षमा करें। मैं आपको और परेशान नहीं करूँगा। इस डिलीवरी में मदद चाहिए तो हमारी टीम से {support} पर संपर्क करें, या यहीं जवाब दें।",
        "ta": "சிரமத்திற்கு மன்னிக்கவும். மேலும் தொந்தரவு செய்ய மாட்டேன். உதவி தேவைப்பட்டால் எங்கள் குழுவை {support}-ல் தொடர்பு கொள்ளுங்கள், அல்லது இங்கேயே பதில் அனுப்புங்கள்.",
    },
    "opted_out": {
        "en": "You will not get any more messages from us about deliveries. Goodbye.",
        "hinglish": "Ab aapko delivery ke baare mein hamari taraf se koi message nahi aayega. Dhanyavaad.",
        "hi": "अब आपको डिलीवरी के बारे में हमारी ओर से कोई मैसेज नहीं आएगा। धन्यवाद।",
        "ta": "இனி டெலிவரி குறித்து எங்களிடமிருந்து எந்த மெசேஜும் வராது. நன்றி.",
    },
    "handoff": {
        "en": "I am connecting you to a person from our delivery team. They will reply here.",
        "hinglish": "Main aapko hamari delivery team ke ek vyakti se jod raha hoon. Woh yahin reply karenge.",
        "hi": "मैं आपको हमारी डिलीवरी टीम के एक व्यक्ति से जोड़ रहा हूँ। वे यहीं जवाब देंगे।",
        "ta": "எங்கள் டெலிவரி குழுவைச் சேர்ந்த ஒருவருடன் இணைக்கிறேன். அவர்கள் இங்கே பதில் அளிப்பார்கள்.",
    },
    "handoff_wait": {
        "en": "Thank you. A person from our team will reply here.",
        "hinglish": "Theek hai. Hamari team se koi yahin reply karega.",
        "hi": "ठीक है। हमारी टीम से कोई यहीं जवाब देगा।",
        "ta": "சரி. எங்கள் குழுவில் ஒருவர் இங்கே பதில் அளிப்பார்.",
    },
    "who_we_are": {
        "en": "This is Dellivery, the courier for your {brand} order. I will never ask for your OTP or bank details.",
        "hinglish": "Yeh Dellivery hai, aapke {brand} order ka courier. Main kabhi OTP ya bank details nahi maangunga.",
        "hi": "यह Dellivery है, आपके {brand} ऑर्डर का कूरियर। मैं कभी OTP या बैंक की जानकारी नहीं माँगूँगा।",
        "ta": "இது Dellivery, உங்கள் {brand} ஆர்டரின் கூரியர். OTP அல்லது வங்கி விவரங்களை ஒருபோதும் கேட்க மாட்டேன்.",
    },
    "which_item": {
        "en": "It is your {brand} order: {item}.",
        "hinglish": "Yeh aapka {brand} order hai: {item}.",
        "hi": "यह आपका {brand} ऑर्डर है: {item}।",
        "ta": "இது உங்கள் {brand} ஆர்டர்: {item}.",
    },
    "pay_cash": {
        "en": "You pay ₹{amount} in cash when the parcel arrives.",
        "hinglish": "Parcel aane par ₹{amount} cash dena hai.",
        "hi": "पार्सल आने पर ₹{amount} नकद देने हैं।",
        "ta": "பார்சல் வரும்போது ₹{amount} ரொக்கமாகச் செலுத்த வேண்டும்.",
    },
    "pay_nothing": {
        "en": "This order is set to online payment, so the courier will not ask for cash.",
        "hinglish": "Yeh order online payment par hai, courier cash nahi maangega.",
        "hi": "यह ऑर्डर ऑनलाइन भुगतान पर है, कूरियर नकद नहीं माँगेगा।",
        "ta": "இந்த ஆர்டர் ஆன்லைன் கட்டணத்தில் உள்ளது, கூரியர் ரொக்கம் கேட்க மாட்டார்.",
    },
    "too_late": {
        "en": "Our last delivery slot is 4 to 8 in the evening, so we cannot come later than that.",
        "hinglish": "Hamara aakhri delivery slot shaam 4 se 8 baje ka hai, uske baad hum nahi aa sakte.",
        "hi": "हमारा आखिरी डिलीवरी स्लॉट शाम 4 से 8 बजे का है, उसके बाद हम नहीं आ सकते।",
        "ta": "எங்கள் கடைசி டெலிவரி நேரம் மாலை 4 முதல் 8 மணி வரை. அதற்குப் பிறகு வர முடியாது.",
    },
    "too_early": {
        "en": "Our first delivery slot is 9 to 12 in the morning, so we cannot come earlier than that.",
        "hinglish": "Hamara pehla delivery slot subah 9 se 12 baje ka hai, usse pehle hum nahi aa sakte.",
        "hi": "हमारा पहला डिलीवरी स्लॉट सुबह 9 से 12 बजे का है, उससे पहले हम नहीं आ सकते।",
        "ta": "எங்கள் முதல் டெலிவரி நேரம் காலை 9 முதல் 12 மணி வரை. அதற்கு முன் வர முடியாது.",
    },
    "sorry_no_attempt": {
        "en": "I am sorry nobody reached you. I have noted this on your parcel for our team.",
        "hinglish": "Maafi chahte hain ki koi aap tak nahi pahuncha. Maine team ke liye yeh aapke parcel par note kar diya hai.",
        "hi": "क्षमा करें कि कोई आप तक नहीं पहुँचा। मैंने टीम के लिए यह आपके पार्सल पर नोट कर दिया है।",
        "ta": "யாரும் உங்களை அணுகாததற்கு மன்னிக்கவும். எங்கள் குழுவுக்காக இதை உங்கள் பார்சலில் குறித்துள்ளேன்.",
    },
    "welcome": {
        "en": "Thank you. Have a good day!",
        "hinglish": "Dhanyavaad. Aapka din shubh ho!",
        "hi": "धन्यवाद। आपका दिन शुभ हो!",
        "ta": "நன்றி. இனிய நாள்!",
    },
    "what_to_change": {
        "en": "No problem, nothing is changed yet. What should I correct?",
        "hinglish": "Koi baat nahi, abhi kuch badla nahi hai. Kya theek karna hai?",
        "hi": "कोई बात नहीं, अभी कुछ बदला नहीं है। क्या ठीक करना है?",
        "ta": "பரவாயில்லை, இன்னும் எதுவும் மாற்றவில்லை. எதைத் திருத்த வேண்டும்?",
    },
    "write_pending": {
        "en": "I have noted this. Our system is slow right now, so I will message you here as soon as it is confirmed.",
        "hinglish": "Maine note kar liya hai. System abhi slow hai, confirm hote hi yahin message karunga.",
        "hi": "मैंने नोट कर लिया है। सिस्टम अभी धीमा है, पक्का होते ही यहीं मैसेज करूँगा।",
        "ta": "குறித்துக்கொண்டேன். எங்கள் சிஸ்டம் இப்போது மெதுவாக உள்ளது; உறுதியானதும் இங்கே தெரிவிக்கிறேன்.",
    },
    "reminder": {
        "en": "Reminder: your {brand} parcel is still with us. Shall we deliver it again? Tell me a day ({days}) and a time, or say RETURN.",
        "hinglish": "Reminder: aapka {brand} parcel abhi hamare paas hai. Dobara deliver karein? Din ({days}) aur time bataiye, ya RETURN likhiye.",
        "hi": "याद दिला दें: आपका {brand} पार्सल अभी हमारे पास है। दोबारा डिलीवर करें? दिन ({days}) और समय बताइए, या RETURN लिखें।",
        "ta": "நினைவூட்டல்: உங்கள் {brand} பார்சல் எங்களிடம் உள்ளது. மீண்டும் டெலிவரி செய்யவா? நாள் ({days}), நேரம் சொல்லுங்கள், அல்லது RETURN என அனுப்புங்கள்.",
    },
    # --- openers when the TMS or the brand's settings change the picture ---
    "open_booked": {
        "en": "Your next delivery is booked {on_day}, {slot}. If you want another day, time or address, just tell me.",
        "hinglish": "Aapki agli delivery {day}, {slot} ke liye book hai. Din, time ya address badalna ho toh bataiye.",
        "hi": "आपकी अगली डिलीवरी {day}, {slot} के लिए तय है। दिन, समय या पता बदलना हो तो बताइए।",
        "ta": "உங்கள் அடுத்த டெலிவரி {day}, {slot} பதிவாகியுள்ளது. நாள், நேரம் அல்லது முகவரி மாற்ற வேண்டுமானால் சொல்லுங்கள்.",
    },
    "already_returning": {
        "en": "This parcel is already marked for return to {brand}. If that is a mistake, tell me and I will get a person from our team.",
        "hinglish": "Yeh parcel {brand} ko return ke liye mark ho chuka hai. Agar yeh galti se hua hai toh bataiye, main team ke kisi vyakti se baat karwata hoon.",
        "hi": "यह पार्सल {brand} को वापसी के लिए दर्ज हो चुका है। अगर यह गलती से हुआ है तो बताइए, मैं टीम के किसी व्यक्ति से बात करवाता हूँ।",
        "ta": "இந்த பார்சல் {brand}-க்குத் திருப்பி அனுப்பப் பதிவாகியுள்ளது. இது தவறு என்றால் சொல்லுங்கள், எங்கள் குழுவில் ஒருவருடன் இணைக்கிறேன்.",
    },
    "open_COD_cash_only": {
        "en": "Cash was not ready at delivery (₹{amount}). Which day ({days}) and time suits you: morning, afternoon or evening? Please keep the cash ready.",
        "hinglish": "Delivery ke time cash ready nahi tha (₹{amount}). Kaunsa din ({days}) aur time theek rahega: subah, dopahar ya shaam? Cash ready rakhiyega.",
        "hi": "डिलीवरी के समय नकद तैयार नहीं था (₹{amount})। कौन सा दिन ({days}) और समय ठीक रहेगा: सुबह, दोपहर या शाम? कृपया नकद तैयार रखें।",
        "ta": "டெலிவரியின் போது பணம் தயாராக இல்லை (₹{amount}). எந்த நாள் ({days}), நேரம் வசதி: காலை, மதியம் அல்லது மாலை? பணத்தைத் தயாராக வைத்திருங்கள்.",
    },
    "open_other": {
        "en": "Our delivery attempt did not work out. Do you still want the parcel? Tell me a day ({days}) and a time: morning, afternoon or evening.",
        "hinglish": "Hamari delivery nahi ho payi. Kya aapko parcel chahiye? Din ({days}) aur time bataiye: subah, dopahar ya shaam.",
        "hi": "हमारी डिलीवरी नहीं हो पाई। क्या आपको पार्सल चाहिए? दिन ({days}) और समय बताइए: सुबह, दोपहर या शाम।",
        "ta": "எங்கள் டெலிவரி முடியவில்லை. பார்சல் வேண்டுமா? நாள் ({days}) மற்றும் நேரம் சொல்லுங்கள்: காலை, மதியம் அல்லது மாலை.",
    },
    "propose": {
        "en": "Shall we come {on_day}, {slot}? Reply YES, or tell me another day ({days}) and time.",
        "hinglish": "Kya hum {day}, {slot} aayein? HAAN likhiye, ya koi aur din ({days}) aur time bataiye.",
        "hi": "क्या हम {day}, {slot} आएँ? हाँ लिखें, या कोई और दिन ({days}) और समय बताइए।",
        "ta": "{day}, {slot} வரலாமா? ஆம் என அனுப்புங்கள், அல்லது வேறு நாள் ({days}), நேரம் சொல்லுங்கள்.",
    },
    "take_your_time": {
        "en": "Sure, take your time. Nothing is booked yet. Reply here when you have decided.",
        "hinglish": "Theek hai, aaram se bataiye. Abhi kuch book nahi hua hai. Decide karke yahin reply kijiye.",
        "hi": "ठीक है, आराम से बताइए। अभी कुछ तय नहीं हुआ है। सोचकर यहीं जवाब दें।",
        "ta": "சரி, நிதானமாகச் சொல்லுங்கள். இன்னும் எதுவும் பதிவு செய்யவில்லை. முடிவு செய்ததும் இங்கே பதில் அனுப்புங்கள்.",
    },
    "ask_team": {
        "en": "I cannot confirm that from here. Our team can: {support}, or say HUMAN and a person will reply in this chat.",
        "hinglish": "Yeh main yahan se confirm nahi kar sakta. Hamari team bata sakti hai: {support}, ya HUMAN likhiye, koi vyakti yahin reply karega.",
        "hi": "यह मैं यहाँ से पक्का नहीं बता सकता। हमारी टीम बता सकती है: {support}, या HUMAN लिखें, कोई व्यक्ति यहीं जवाब देगा।",
        "ta": "இதை என்னால் இங்கிருந்து உறுதி செய்ய முடியாது. எங்கள் குழு உதவும்: {support}, அல்லது HUMAN என அனுப்பினால் ஒருவர் இங்கேயே பதிலளிப்பார்.",
    },
    "ask_address_or_same": {
        "en": "The courier could not find the address we have. Please send the house/flat number and street, a landmark and the 6-digit pincode. If the old address is right, reply ADDRESS IS CORRECT.",
        "hinglish": "Courier ko hamare paas wala address nahi mila. Please ghar/flat number aur gali, landmark aur 6 digit ka pincode bhejiye. Purana address sahi hai toh ADDRESS SAHI HAI likhiye.",
        "hi": "कूरियर को हमारे पास दर्ज पता नहीं मिला। कृपया मकान/फ्लैट नंबर और गली, लैंडमार्क और 6 अंकों का पिनकोड भेजिए। पुराना पता सही है तो पता सही है लिखें।",
        "ta": "எங்களிடம் உள்ள முகவரியைக் கூரியரால் கண்டுபிடிக்க முடியவில்லை. வீடு/பிளாட் எண், தெரு, அடையாளம், 6 இலக்க பின்கோடு அனுப்புங்கள். பழைய முகவரி சரி என்றால் முகவரி சரி என அனுப்புங்கள்.",
    },
    "deliver_or_return": {
        "en": "I can deliver the parcel again, or return it. Which would you like?",
        "hinglish": "Main parcel dobara deliver karwa sakta hoon, ya return. Kya karna hai?",
        "hi": "मैं पार्सल दोबारा डिलीवर करवा सकता हूँ, या वापस भेज सकता हूँ। क्या करना है?",
        "ta": "பார்சலை மீண்டும் டெலிவரி செய்யலாம், அல்லது திருப்பி அனுப்பலாம். எது வேண்டும்?",
    },
    "noted": {
        "en": "I am passing your request to the courier with the booking.",
        "hinglish": "Aapki baat booking ke saath courier tak pahuncha raha hoon.",
        "hi": "आपकी बात बुकिंग के साथ कूरियर तक पहुँचा रहा हूँ।",
        "ta": "உங்கள் கோரிக்கையை பதிவுடன் கூரியருக்குத் தெரிவிக்கிறேன்.",
    },
    "pay_here": {
        "en": "This order is already set to online payment. Pay ₹{amount} here: {link}",
        "hinglish": "Yeh order pehle se online payment par hai. ₹{amount} yahan pay kijiye: {link}",
        "hi": "यह ऑर्डर पहले से ऑनलाइन भुगतान पर है। ₹{amount} का भुगतान यहाँ कीजिए: {link}",
        "ta": "இந்த ஆர்டர் ஏற்கனவே ஆன்லைன் கட்டணத்தில் உள்ளது. ₹{amount} இங்கே செலுத்துங்கள்: {link}",
    },
    "already_prepaid": {
        "en": "This order is already set to online payment, so the courier will not ask for cash. When should we deliver?",
        "hinglish": "Yeh order pehle se online payment par hai, courier cash nahi maangega. Delivery kab karein?",
        "hi": "यह ऑर्डर पहले से ऑनलाइन भुगतान पर है, कूरियर नकद नहीं माँगेगा। डिलीवरी कब करें?",
        "ta": "இந்த ஆர்டர் ஏற்கனவே ஆன்லைன் கட்டணத்தில் உள்ளது, கூரியர் ரொக்கம் கேட்க மாட்டார். எப்போது டெலிவரி செய்யலாம்?",
    },
    "reminder_slot": {
        "en": "Reminder: we still need a delivery time for your {brand} parcel. Tell me a day ({days}) and morning, afternoon or evening.",
        "hinglish": "Reminder: aapke {brand} parcel ke liye delivery ka time abhi chahiye. Din ({days}) aur subah, dopahar ya shaam bataiye.",
        "hi": "याद दिला दें: आपके {brand} पार्सल की डिलीवरी का समय अभी तय नहीं है। दिन ({days}) और सुबह, दोपहर या शाम बताइए।",
        "ta": "நினைவூட்டல்: உங்கள் {brand} பார்சலுக்கு டெலிவரி நேரம் இன்னும் தேவை. நாள் ({days}), காலை, மதியம் அல்லது மாலை சொல்லுங்கள்.",
    },
    "call_link": {
        "en": "Prefer to talk? {url}",
        "hinglish": "Bolkar batana chahte hain? {url}",
        "hi": "बोलकर बताना चाहते हैं? {url}",
        "ta": "பேசிச் சொல்ல விரும்புகிறீர்களா? {url}",
    },
}


def day_label(day, language):
    day = schedule.as_date(day)
    offset = (day - schedule.ist_now().date()).days
    text = f"{WEEKDAYS[language][day.weekday()]} {day.day} {MONTHS[language][day.month - 1]}"
    return f"{RELATIVE[language][offset]} ({text})" if 0 <= offset <= 2 else text


def days_label(language):
    return ", ".join(f"{WEEKDAYS[language][d.weekday()]} {d.day}" for d in schedule.open_days())


def render(key, language, **values):
    """Fill one template. Dates and slots are turned into the customer's language here."""
    if isinstance(values.get("day"), (str, date)):
        label = day_label(values["day"], language)
        relative = label.split(" (")[0] in RELATIVE[language]
        values.update(day=label, on_day=label if relative else f"on {label}")
    if values.get("slot") in schedule.SLOTS:
        values["slot"] = SLOTS[language][values["slot"]]
    values.setdefault("days", days_label(language))
    text = T[key][language].format(**values)
    return text[:1].upper() + text[1:]
