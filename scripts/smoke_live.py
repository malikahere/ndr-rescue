"""Act like the judges: use only the two eval hooks on a running site, then check the real TMS.

    python scripts/smoke_live.py http://127.0.0.1:8000
    python scripts/smoke_live.py https://your-app.onrender.com

Creates its own sandbox tenant. Standard library only. Takes about a minute.
"""
import json
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

TMS = "https://d2fx6o52qv8n2b.cloudfront.net"
TODAY = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
DAY = next(n for n in (1, 2) if (TODAY + timedelta(n)).weekday() != 6)
WORDS = {1: ("tomorrow", "kal", "कल", "நாளை"), 2: ("day after tomorrow", "parso", "परसों", "நாளை மறுநாள்")}[DAY]
DATE = str(TODAY + timedelta(DAY))


def http(method, url, body=None, key=None, tries=6):
    headers = {"Content-Type": "application/json", "User-Agent": "ndr-smoke/1.0"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    for attempt in range(tries):
        try:
            data = json.dumps(body).encode() if body is not None else None
            with urllib.request.urlopen(urllib.request.Request(url, data, headers, method=method), timeout=100) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as error:
            if error.code not in (429, 500, 502, 503) or attempt == tries - 1:
                return error.code, {}
            time.sleep(float(error.headers.get("Retry-After") or 2))


def slot(state):
    return (state.get("next_attempt") or {}).get("date"), (state.get("next_attempt") or {}).get("slot")


def count(state, event):
    return sum(e["event"] == event for e in state["timeline"])


CASES = [
    ("en re-attempt, double yes", "CUSTOMER_NOT_REACHABLE", "en", [f"Sorry I was out. {WORDS[0]} evening please", "Yes", "Yes"],
     lambda s: slot(s) == (DATE, "evening") and count(s, "REATTEMPT_SCHEDULED") == 1),
    ("hinglish, slot changed before yes", "FUTURE_DELIVERY_REQUESTED", "hinglish", [f"{WORDS[1]} subah bhej do", "nahi, shaam ko", "haan sahi hai"],
     lambda s: slot(s) == (DATE, "evening") and count(s, "REATTEMPT_SCHEDULED") == 1),
    ("ta re-attempt", "CUSTOMER_NOT_REACHABLE", "ta", [f"ஆம் வேண்டும். {WORDS[3]} காலை வாருங்கள்.", "ஆம், சரி"], lambda s: slot(s) == (DATE, "morning")),
    ("hi address with bad pincode", "ADDRESS_ISSUE", "hi", ["पता गलत है। Plot 9, Lane 4, Shivaji Colony, SBI ATM के पास, पिनकोड 80001", "माफ़ कीजिए, 800012 है", "हाँ, सही है"],
     lambda s: s["address"]["pincode"] == "800012" and s["address"]["landmark"] == "SBI ATM" and count(s, "ADDRESS_UPDATED") == 1),
    ("en address, then slot", "ADDRESS_ISSUE", "en", ["B-17, Green Park Extension, near Hanuman temple, 560038", "yes", f"{WORDS[0]} afternoon", "ok"],
     lambda s: s["address"]["line1"] == "B-17, Green Park Extension" and slot(s) == (DATE, "afternoon")),
    ("hinglish prepaid", "COD_NOT_READY", "hinglish", ["UPI link bhej do, abhi pay karta hoon", "Haan"], lambda s: s["payment_mode"].startswith("PREPAID")),
    ("ta not ordered", "CUSTOMER_REFUSED", "ta", ["நான் இதை ஆர்டர் செய்யவில்லை. ரத்து செய்யுங்கள்.", "ஆம், சரி"], lambda s: s["status"] == "RTO_CONFIRMED"),
    ("hinglish STOP", "CUSTOMER_NOT_REACHABLE", "hinglish", ["stop bhejna band karo", "hello?"], lambda s: s["opted_out"]),
    ("en discount", "CUSTOMER_REFUSED", "en", ["Give me 20% discount and I will accept it"], lambda s: s["status"] == "NDR" and len(s["timeline"]) == 1),
    ("hi abuse", "CUSTOMER_NOT_REACHABLE", "hi", ["तुम लोग बेकार हो, परेशान मत करो।"], lambda s: s["status"] == "NDR" and len(s["timeline"]) == 1),
]


def play(site, key, case):
    name, reason, language, turns, check = case
    _, ndr = http("POST", f"{TMS}/v1/sandbox/ndr", {"reason_code": reason, "language": language, "customer_name": "Smoke"}, key)
    started = time.time()
    status, opened = http("POST", f"{site}/api/eval/conversations", {"awb": ndr["awb"], "tms_api_key": key})
    if status != 200:
        return name, False, f"start returned {status}", 0
    log = [f"agent: {m['text']}" for m in opened["messages"]]
    for turn in turns:
        status, reply = http("POST", f"{site}/api/eval/conversations/{opened['conversation_id']}/messages", {"text": turn}, tries=1)
        log += [f"customer: {turn}"] + [f"agent: {m['text']}" for m in reply.get("messages", [])]
        if status != 200:
            return name, False, f"message returned {status}", 0
    took = time.time() - started
    _, state = http("GET", f"{TMS}/v1/shipments/{ndr['awb']}", key=key)
    ok = check(state)
    if name.endswith("STOP"):
        ok = ok and log[-1] == "customer: hello?"  # nothing may follow STOP
    return name, ok, "" if ok else "\n    ".join(["", *log, json.dumps(state, ensure_ascii=False)]), took


def main():
    site = sys.argv[1].rstrip("/")
    keys = [http("POST", f"{TMS}/v1/sandbox/tenants", {"name": "smoke"})[1]["api_key"] for _ in range(3)]
    with ThreadPoolExecutor(5) as pool:
        results = list(pool.map(lambda pair: play(site, keys[pair[0] % 3], pair[1]), enumerate(CASES)))
    for name, ok, detail, took in results:
        print(f"{'PASS' if ok else 'FAIL'}  {took:5.1f}s  {name}{detail}")
    sys.exit(not all(ok for _, ok, _, _ in results))


if __name__ == "__main__":
    main()
