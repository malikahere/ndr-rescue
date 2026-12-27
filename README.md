# NDR Rescue

When a cash-on-delivery parcel fails, this agent messages the customer in English, Hinglish, Hindi or Tamil, fixes the slot, address or payment, or confirms a return, and writes the result to the Dellivery TMS exactly once. The desk watches every chat in a console and can take over at any point.

**[Live app](https://ndr-rescue-gw6l.onrender.com)** · [Architecture and trade-offs](ARCHITECTURE.md) · [Problem, users and scope](docs/discovery.md)

## The problem, and why this is cost-effective

About 18% of cash-on-delivery orders fail on the first attempt, and each return costs the brand ₹150 to ₹200. The desk phones customers by hand and reaches about 35%, usually after the parcel is already marked for return. In the 2,000 sample events, about 87% failed for a reason a chat can fix.

| Problem today | What the agent does |
|---|---|
| Calls are slow and late | Reads failures from the TMS and messages the customer, aiming for 30 minutes within contact hours |
| Unreachable | Chat they can answer when free, one reminder, then a new day and time |
| Wrong address | Takes the correction, checks the pincode, updates the TMS |
| No cash ready | Offers online payment |
| "Not ordered" or refused | Confirms the return, so no further attempt is wasted |
| Many languages | Chats in all four |
| Desk busy with routine calls | Handles routine chats, passes unclear ones to a person |

**Messaging one customer costs about ₹0.45** (3 messages at ₹0.145), so **avoiding a single ₹150 return pays for about 335 customers**. For a brand with 1,000 such orders, about 180 fail and messaging them all costs about ₹80:

| Failures saved from return | Return cost saved | Left after messaging |
|---|---|---|
| 5% (9) | ₹1,350 to ₹1,800 | ₹1,270 to ₹1,720 |
| 10% (18) | ₹2,700 to ₹3,600 | ₹2,620 to ₹3,520 |
| 20% (36) | ₹5,400 to ₹7,200 | ₹5,320 to ₹7,120 |

- **Per rescue:** ₹1.38 on the 300 sample chats, against a limit of ₹10, including chats that led nowhere. Fewer people will reply in a live pilot, so expect more.
- **Why it stays cheap:** rules handle almost everything. The LLM was needed for 11 messages in 180 test chats.
- **What is assumed:** the percentages are examples, not results. The sandbox has no real customers and never reports a final delivery, so a pilot must measure the true figure against parcels that would have arrived anyway. The message price comes from public price lists, so check it against the real contract. Desk time, hosting and GST are not included.

## Try it in two minutes

1. Pick a failure reason and a language on the home page and start a chat. It creates a real NDR in the TMS sandbox, and the TMS state and timeline update next to the chat.
2. Try `parso shaam bhej do`, a wrong pincode, `give me 20% off`, or `STOP`.
3. Press "skip the wait" to see the one reminder, then the hand-over to the desk.
4. Open the console, take over that chat, and write to the customer.

| Demo login (sandbox data) | Password | Can do |
|---|---|---|
| `ops` | `rescue-ops-demo` | Conversations, takeover, metrics |
| `lead` | `rescue-lead-demo` | The same, plus brand settings and the LLM audit |

Set `OPS_PASSWORD` and `LEAD_PASSWORD` to change them.

## What works

| Requirement | Status | Where |
|---|---|---|
| M1 Discovery note | Done | [docs/discovery.md](docs/discovery.md) |
| M2 TMS client: retries, backoff, rate limit, pagination, idempotency | Done | [rescue/tms.py](rescue/tms.py) |
| M3 Conversation agent, 4 languages, one reminder | Done | [rescue/agent/](rescue/agent/) |
| M4 Exactly-once write-back and timeline | Done | [writeback.py](rescue/services/writeback.py) |
| M5 Console: live list, filters, takeover, metrics | Done | [console.py](rescue/views/console.py) |
| M6 STOP, masking, no promises | Done | [signals.py](rescue/agent/signals.py), [masking.py](rescue/agent/masking.py) |
| G1 Eval harness and cost per rescue | Done | [run_eval.py](rescue/management/commands/run_eval.py) |
| G2 Tone, actions and languages per brand | Done | Console → Brands |
| Extra: headline figures and estimated savings | Done | Console → Metrics. [metrics.py](rescue/services/metrics.py). Saved = recovered shipments × ₹150 to ₹200 (`RTO_COST_INR`) |
| Extra: risk score per shipment, with reasons | Done | [risk.py](rescue/services/risk.py). Rules, not a trained model |
| Bonus: Hindi and Tamil script, pincode check during the chat | Done | |
| Bonus: voice call | Done (in browser) | Two-way: speak English, Hindi or Hinglish, switch at any time, interrupt the agent. [voice.py](rescue/services/voice.py), [vad.js](rescue/static/rescue/vad.js). Does not dial a real phone. Tamil speech needs a Tamil voice on the computer: Edge has one, Chrome may not |
| Extra: LLM labels messages the rules cannot read | Done | [llm.py](rescue/agent/llm.py). Live with a free Groq model |

**Known limits**

- *Rescued* means a new delivery is booked and has not failed again, because the sandbox never reports "delivered".
- *Successful re-attempts* are bookings whose day has passed without a new failure, for the same reason.
- The risk points are our judgement. They need checking against real deliveries in a pilot.
- WhatsApp is a web chat that looks like it. No real numbers are messaged.
- A message with both STOP and a delivery request is treated as STOP.
- Unusual phrasing leads to a clarifying question. After three rounds without progress, a person takes over.

## Run it locally

Python 3.11 or newer. SQLite is the default, and a sandbox TMS account is created on first start.

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # every setting is explained there
python manage.py migrate
python manage.py seed_users
python manage.py runserver           # terminal 1
python manage.py run_worker          # terminal 2: polling, first messages, reminders, parked writes
```

No LLM key is needed. To switch on the fallback, set `GROQ_API_KEY` (free plan) or `ANTHROPIC_API_KEY` in `.env` or the host's settings, restart, and run `python manage.py check_llm`. The live site uses the Groq key.

The same Groq key gives voice calls Whisper, which detects the language itself. The free plan allows about 20 spoken turns a minute; beyond that, or without a key, the browser's own speech recognition takes over and the two sides take turns. The recording is sent to Groq and not stored by us. Unlike text for the LLM, sound cannot be masked first. `VOICE_STT=0` switches it off.

<details>
<summary><b>Deploy on Render + Neon, both free</b></summary>

1. Create a Postgres database on [Neon](https://neon.tech) and copy the connection string.
2. On [Render](https://render.com): New → Blueprint → pick this repo. [render.yaml](render.yaml) does the rest.
3. Paste the connection string as `DATABASE_URL`. The LLM keys are optional.
4. When it is live, run `python scripts/smoke_live.py https://your-app.onrender.com`.

One container runs the web server and the worker ([start.sh](start.sh)). The [Dockerfile](Dockerfile) does the same on any other host. Keep `SECRET_KEY` stable: it also encrypts the stored phone numbers and TMS keys.

</details>

## Test hooks

On only when `EVAL_HOOKS_ENABLED=1`. Each call returns after the TMS write is settled. After STOP, `messages` is empty. The hooks ignore brand settings, because the demo logins are public.

```bash
curl -X POST $SITE/api/eval/conversations -H 'Content-Type: application/json' \
     -d '{"awb": "DLV...", "tms_api_key": "..."}'
# {"conversation_id": "...", "messages": [{"text": "..."}]}

curl -X POST $SITE/api/eval/conversations/$ID/messages -H 'Content-Type: application/json' \
     -d '{"text": "kal shaam ko bhej do"}'
# {"messages": [{"text": "..."}]}
```

## Checks

```bash
python manage.py test tests                                          # 162 tests, SQLite or Postgres
node --test tests/vad.test.mjs                                    # turn-taking on voice calls
python manage.py run_eval eval/data/sample_conversations.jsonl       # the 300 sample customers
python manage.py run_eval "eval/data/holdout_*.jsonl" --failures     # prints wrong transcripts
python scripts/smoke_live.py https://ndr-rescue-gw6l.onrender.com  # 10 chats through the hooks, checked in the real TMS
```

The eval plays each customer through the whole system and compares what the TMS holds with the expected result. Its fake TMS fails 10% of calls and loses the response of 15% of successful writes. A duplicate write counts as a failure.

| Set | Result | What it tells you |
|---|---|---|
| 300 sample conversations | 300 / 300 | The rules were written against these, so only that nothing broke |
| 180 dev conversations, first run | 147 / 180 (82%) | Early version on unseen text |
| **180 sealed conversations, first run** | **159 / 180 (88%)** | **The best estimate for new customers** |
| All 640 extra conversations, after fixes | 639 / 640 | Regression only: I have seen these now |

The dev, red-team and sealed conversations were written by AI agents, not real customers. The sealed set was opened once, at the end. Its two harmful misses, a return booked for someone who wanted to pay online and a delivery booked one day early, are fixed and tested.

## My role: product ownership, acceptance testing and release control

I directed this project from the brief to production, with Claude Code as the engineer writing the code. I was accountable for scope, quality and what was released.

| Area | What I did | Result |
|---|---|---|
| Product direction | Set priorities after the first version and decided the customer experience | WhatsApp-style chat, voice calls in all four languages |
| Acceptance testing | Used the product as customer and desk, and reported defects | Fixed: English-only voice calls, and questions that continued after a hand-over |
| Business review | Commissioned a test from a business team's view and approved the five fixes | Metrics per source, desk queue by waiting time, direct answers |
| Metrics integrity | Challenged the live-feed data, the low rescue rate and a misleading resolution time | The console explains the low rate, and hides the median until 5 chats are resolved |
| Scope control | Reviewed working features and removed those I did not want to ship | Desk alerts and a savings calculator withdrawn |
| Technology choice | Chose a free model over a paid one for the LLM fallback | Groq in production, no model cost on the free plan |
| Release control | Reviewed changes locally and approved them before release | Tested releases to the public site |

<details>
<summary><b>What changed after trying it out: nine fixes</b></summary>

I tried the first version by hand, then had Claude Code test it the way a business team would.

| What was wrong | Now |
|---|---|
| The rescue rate mixed live, demo, sample and test chats | Each source is counted on its own, live feed first. Its rate is close to 0% because sandbox customers are made up and almost never answer, and the page says so |
| "I have reported this to the delivery team", but nobody was told | It says what really happens: a note on the parcel, sent to the courier with the booking. The desk can filter for it |
| Customers waiting for a person were mixed in with silent ones | They come first, longest wait on top |
| After "I am connecting you to a person", an "ok" restarted the questions | The agent waits for the person |
| "What did I order?", "How much?" and "Is this a scam?" got the same block of text | Each gets its own short answer |
| "Can you deliver at 9 pm?" got "Which day?" | It says the last slot is 4 to 8, in all four languages |
| Voice calls spelled out Hinglish words | A Hindi voice speaks Hinglish, a Tamil one Tamil |
| `stop kar do` and similar were not always understood | They end the chat, and "near the bus stop" does not |
| Plain white pages | A WhatsApp look |

</details>

## AI usage log

| What | How AI was used |
|---|---|
| Tool | Claude Code with Claude Opus 5.6 |
| Code, tests, documents | Written by Claude Code from the brief, the kick-off transcript, the sample data and my instructions (Django and HTML, commit as we go) |
| TMS behaviour | Claude Code probed the sandbox first, and found that idempotency keys are shared across a whole account and that a past slot is accepted |
| Review | Separate AI agents attacked the finished build: one per language, one on the write path and security, one on the UI, one as a strict judge. This led to the shipment lease, the strict "yes" check and the rewritten metrics |
| Test conversations | AI-written, as described above |
| Inside the product | Rules decide and templates speak. The optional LLM labels one masked message, and never writes to a customer or to the TMS |
