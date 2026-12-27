# NDR Rescue

When a cash-on-delivery parcel fails, this agent messages the customer in their own language (English, Hinglish, Hindi or Tamil), fixes the slot, address or payment, or confirms a return, and writes the result to the Dellivery TMS exactly once. The NDR desk watches every chat in a console and can take over at any point.

- **Live app:** https://ndr-rescue-gw6l.onrender.com
- **Why it is built this way:** [ARCHITECTURE.md](ARCHITECTURE.md)
- **The problem, users and scope:** [docs/discovery.md](docs/discovery.md)

## Try it in two minutes

1. Open the home page, pick a failure reason and a language, and start a chat. It creates a real NDR in the TMS sandbox. The TMS state and timeline update next to the chat.
2. Try `parso shaam bhej do`, a wrong pincode, `give me 20% off`, or `STOP`.
3. Press "skip the wait" under the chat to see the one reminder, then the hand-over to the desk.
4. Open the console, take over that chat, and write to the customer.

| Login | Password | Can do |
|---|---|---|
| `ops` | `rescue-ops-demo` | Conversations, takeover, metrics |
| `lead` | `rescue-lead-demo` | The same, plus brand settings and the LLM audit |

These are demo logins on sandbox data. Set `OPS_PASSWORD` and `LEAD_PASSWORD` to change them.

## Run it locally

Python 3.11 or newer. No other services needed: SQLite is the default, and a sandbox TMS account is created on first start.

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
python manage.py migrate
python manage.py seed_users
python manage.py runserver           # terminal 1
python manage.py run_worker          # terminal 2: polling, first messages, reminders, parked writes
```

Every setting is explained in [.env.example](.env.example). The agent needs no LLM key. To switch on the optional fallback, set `GROQ_API_KEY` (free plan) or `ANTHROPIC_API_KEY` in `.env` (or in the host's environment settings), restart, and check it with `python manage.py check_llm`. It is off on the live site.

## Test hooks

On only when `EVAL_HOOKS_ENABLED=1`. Each call returns after the TMS write is settled.

```bash
curl -X POST $SITE/api/eval/conversations -H 'Content-Type: application/json' \
     -d '{"awb": "DLV...", "tms_api_key": "..."}'
# {"conversation_id": "...", "messages": [{"text": "..."}]}

curl -X POST $SITE/api/eval/conversations/$ID/messages -H 'Content-Type: application/json' \
     -d '{"text": "kal shaam ko bhej do"}'
# {"messages": [{"text": "..."}]}
```

After STOP, `messages` is an empty list. The hooks ignore brand settings, because the demo logins are public.

## Checks

```bash
python manage.py test tests                                          # 131 tests, SQLite or Postgres
python manage.py run_eval eval/data/sample_conversations.jsonl       # the 300 sample customers
python manage.py run_eval "eval/data/holdout_*.jsonl" --failures     # prints wrong transcripts
python scripts/smoke_live.py https://ndr-rescue-gw6l.onrender.com  # 10 chats through the hooks, checked in the real TMS
```

The eval plays each customer through the whole system against a fake TMS that fails 10% of calls and loses the response of 15% of successful writes. It then compares what the TMS holds with the expected result. A duplicate write counts as a failure.

| Set | Result | What it tells you |
|---|---|---|
| 300 sample conversations | 300 / 300 | The rules were written against these, so this only shows that nothing broke |
| 180 dev conversations, first run | 147 / 180 (82%) | Early version on unseen text |
| **180 sealed conversations, first run** | **159 / 180 (88%)** | **The best estimate for new customers** |
| All 640 extra conversations, after fixes | 639 / 640 | Regression only: I have seen these now |

The dev, red-team and sealed conversations were written by AI agents, not by real customers. The sealed set was opened once, at the end. Its two harmful misses were a return booked for someone who wanted to pay online, and a delivery booked one day early. Both are fixed and tested.

**Cost:** ₹1.38 per rescue on the sample set, against a limit of ₹10. This counts ₹0.145 for every message we send, including chats that led nowhere. It leaves out the desk's time and GST. The message price is an assumption taken from public price lists, so check it against the real contract. In a live pilot fewer people will reply, so expect a higher number.

## What works

| Requirement | Status | Where |
|---|---|---|
| M1 Discovery note | Done | [docs/discovery.md](docs/discovery.md) |
| M2 TMS client: retries, backoff, rate limit, pagination, idempotency | Done | [rescue/tms.py](rescue/tms.py) |
| M3 Conversation agent, 4 languages, one reminder | Done | [rescue/agent/](rescue/agent/) |
| M4 Exactly-once write-back and timeline | Done | [rescue/services/writeback.py](rescue/services/writeback.py) |
| M5 Console: live list, filters, takeover, metrics | Done | [rescue/views/console.py](rescue/views/console.py) |
| M6 STOP, masking, no promises | Done | [signals.py](rescue/agent/signals.py), [masking.py](rescue/agent/masking.py) |
| G1 Eval harness and cost per rescue | Done | [run_eval.py](rescue/management/commands/run_eval.py) |
| G2 Tone, actions and languages per brand | Done | Console → Brands |
| Bonus: Hindi and Tamil script | Done | |
| Bonus: pincode check during the chat | Done | |
| Bonus: voice call | Demo | In the browser. It does not dial a phone. Tamil speech needs a Tamil voice on the computer: Edge has one, Chrome may not |
| LLM fallback | Optional. Works with a free Groq key (tested with the real model). The Claude option is only tested with a stand-in | [llm.py](rescue/agent/llm.py) |

## What changed after trying it out

I tried the first version by hand, then had Claude Code test it the way a business team would. These were fixed:

| What was wrong | Now |
|---|---|
| The rescue rate mixed live, demo, sample and test chats | Each source is counted on its own, and the live feed is the default. Its rate is close to 0% because sandbox customers are made up and almost never answer, and the page says so |
| "I have reported this to the delivery team", but nobody was told | It says what really happens: a note on the parcel, which goes to the courier with the booking. The desk can filter for it |
| Customers waiting for a person were mixed in with silent ones | They come first, longest wait on top |
| After "I am connecting you to a person", an "ok" restarted the questions | The agent waits for the person |
| "What did I order?", "How much?" and "Is this a scam?" got the same block of text | Each gets its own short answer |
| "Can you deliver at 9 pm?" got "Which day?" | It says the last slot is 4 to 8, in all four languages |
| Voice calls spelled out Hinglish words | Hinglish is spoken by a Hindi voice, Tamil by a Tamil one |
| `stop kar do` and similar were not always understood | They end the chat, and "near the bus stop" does not |
| Plain white pages | A WhatsApp look |

**Known limits**

- The sandbox never reports "delivered", so *rescued* means a new delivery is booked and has not failed again.
- WhatsApp is a web chat that looks like it. No real numbers are messaged.
- A message with both STOP and a delivery request is treated as STOP.
- Unusual phrasing leads to a clarifying question. After three rounds without progress, a person takes over.

## Deploy (Render + Neon, both free)

1. Create a Postgres database on [Neon](https://neon.tech) and copy the connection string.
2. On [Render](https://render.com): New → Blueprint → pick this repo. [render.yaml](render.yaml) does the rest.
3. Paste the connection string as `DATABASE_URL`. `GROQ_API_KEY` and `ANTHROPIC_API_KEY` are optional.
4. When it is live, run `python scripts/smoke_live.py https://your-app.onrender.com`.

One container runs the web server and the worker ([start.sh](start.sh)). The [Dockerfile](Dockerfile) runs the same thing on any other host. Keep `SECRET_KEY` stable: it also encrypts the stored phone numbers and TMS keys.

## AI usage log

| What | How AI was used |
|---|---|
| Tool | Claude Code with Claude Opus 5.6 |
| Code, tests and documents | Written by Claude Code from the brief, the kick-off transcript, the sample data and my instructions (Django and HTML, commit as we go) |
| TMS behaviour | Claude Code probed the sandbox first. That is how we found that idempotency keys are shared across a whole account, and that a past slot is accepted |
| Review | Separate AI agents attacked the finished build: one per language, one on the write path and security, one on the UI, one as a strict judge. Their findings led to the shipment lease, the strict "yes" check and the rewritten metrics |
| My part | I set the direction, tried the app by hand, reported what was wrong, chose what to fix, and rejected features I did not want (desk alerts, a savings calculator). Claude Code wrote the fixes |
| Test conversations | AI-written, as described above |
| Inside the product | Rules decide and templates speak. An LLM is an optional fallback that labels one masked message. It never writes to a customer or to the TMS |
