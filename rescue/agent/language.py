"""Which language did the customer just write in?"""
import re

NORTH = {"Delhi", "Lucknow", "Patna", "Jaipur", "Mumbai"}
TAMIL_NADU = {"Chennai", "Coimbatore"}

HINGLISH = set(
    """haan han haa ha hanji ji nahi nhi nahin nai mat hai hain hu hoon ho tha thi mein main mai me mera meri mere mujhe
    hum humein aap tum ka ki ke ko se aur ya lekin magar kal parso parson aaj abhi subah subha savere dopahar dopehar
    dophar shaam sham raat baje baad pehle bhej bhejo bhejna bhejdo dena dedo karo kar karna kardo karke karenge do dijiye
    lao lana aana aao aa jao jana le lo lunga lungi loonga lena chahiye chaiye kya kyu kyun kaun kab kahan kitna kitne
    paisa paise wapas vapas theek thik tik sahi galat ghar pata paas samne bhai bhaiya yaar phir fir band raha rahi rahe
    gaya gayi gaye bilkul zaroor pakka wala wali koi kuch sab abhi jaldi din mahina rupaye bolo batao suno mangwaya mangaya
    somvar mangalvar budhvar guruvar shukravar shanivar ravivar itwar bakwas bekaar bekar pagal accha acha chalega nakad""".split()
)
TANGLISH = set(
    """naalai nalai naalaiku nalaiku naalaki naalaikku nalaikku innaiku inniku indru kaalai kaalaila kaalaiyil kalaila maalai
    maalaila malai saayangalam sayangalam sayankalam madhiyam mathiyam madhyanam venum vendum venam vendam venda illa illai
    iruken irukken irundhen irunthen varalam vaanga vanga anuppunga anupunga pannunga panunga pannala pannalai panna sari seri
    aama aamaa aamam enakku enaku naan nan ungal unga idhu ithu enna yaaru epo eppo mani manikku thiruppi thirupi kudunga
    kudutha tharuveengala romba konjam veedu vittu veetla la ku dhan thaan pakkathula pakkathil kitta edhirla""".split()
)
ENGLISH = set(
    """the is are was were i my me you your it this that please pls plz want need can could will would not dont don't do did
    didn't come deliver delivery send give tomorrow tmrw tomorow today evening morning afternoon after before order ordered
    cancel return pay online cash address wrong correct near for to in at on of and but or have has had no yes what who when
    where why how much stop never any someone home house available okay fine thanks sorry missed call day""".split()
)
# Words that say nothing about the language: keep talking in whatever we were using.
ADDRESS_WORDS = "address flat house no number street road lane cross main near opposite behind next to block sector phase floor tower nagar colony apartment apartments society landmark pincode pin temple school hospital bank park station bus stop shop store gate metro mall market the and"
NEUTRAL = set((ADDRESS_WORDS + " online upi cod link parcel order delivery ok okay okey k kk yes no stop y n done sure hi hello hey correct right confirm thanks ty discount refund cancel").split())


def detect(text, current):
    """Return en / hinglish / hi / ta, or `current` when the message gives no real evidence."""
    if re.search(r"[\u0B80-\u0BFF]", text):
        return "ta"
    if re.search(r"[\u0900-\u097F]", text):
        return "hi"
    words = re.findall(r"[a-z']+", text.lower())
    informative = [w for w in words if w not in NEUTRAL]
    if not informative:
        return current
    tamil = sum(w in TANGLISH for w in informative)
    hindi = sum(w in HINGLISH for w in informative)
    english = sum(w in ENGLISH for w in informative)
    if tamil and tamil >= hindi:
        return "ta"
    # "do", "me", "to", "main" exist in both; one Hindi-only word among English ones is enough.
    strong_hindi = sum(w in HINGLISH and w not in ("do", "me", "main", "ho", "band", "sab", "din", "se") for w in informative)
    if strong_hindi and (strong_hindi * 3 >= english):
        return "hinglish"
    return "en" if english else current


def opening_language(preferred, city, allowed):
    """Best guess before the customer has said anything."""
    if preferred:
        guess = preferred
    elif city in TAMIL_NADU:
        guess = "ta"
    elif city in NORTH:
        guess = "hinglish"
    else:
        guess = "en"
    return guess if guess in allowed else (allowed[0] if allowed else "en")
