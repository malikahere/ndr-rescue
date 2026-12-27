# Architecture

One Django app, one background worker, one database. The main idea: **the conversation may be fuzzy, the write to the TMS may not.** So the part that understands people and the part that changes shipments are separate, and only a clear "yes" to a plan we read back connects them.

## The pieces

```mermaid
flowchart LR
    C[Customer<br/>web chat or voice] --> W
    J[Eval hooks] --> W
    D[NDR desk<br/>console] --> W
    subgraph App
        W[Views] --> O[Orchestrator]
        K[Worker<br/>poll, first message,<br/>reminder, parked writes] --> O
        O --> A[Agent<br/>rules and templates]
        A -. "unclear message, masked" .-> L[LLM<br/>returns a label only]
        O --> B[Write-back<br/>outbox]
        B --> T[TMS client<br/>retry, rate limit]
        K --> T
    end
    T <--> X[(Dellivery TMS)]
    X -. webhook hint .-> W
    O <--> P[(Postgres / SQLite)]
    B <--> P
```

| Piece | Job | File |
|---|---|---|
| Agent | Pure function: draft + message → reply, new draft, planned writes. No database, no network | [brain.py](rescue/agent/brain.py) |
| Consent | Decides whether a message is a real yes | [consent.py](rescue/agent/consent.py) |
| Orchestrator | Loads, locks, saves, sends. The only code that runs a decision | [orchestrator.py](rescue/services/orchestrator.py) |
| Write-back | Outbox, retries, read-back | [writeback.py](rescue/services/writeback.py) |
| Desk queue | Who to answer first. Nothing extra is stored: the wait is read from the timeline | [queue.py](rescue/services/queue.py) |
| TMS client | Timeouts, backoff, `Retry-After`, 30 calls a minute, paging | [tms.py](rescue/tms.py) |
| Worker | Everything that happens without a customer message | [worker.py](rescue/services/worker.py) |

## One message, start to finish

```mermaid
sequenceDiagram
    participant C as Customer
    participant O as Orchestrator
    participant DB as Database
    participant T as TMS
    C->>O: "haan" (yes to the plan we read back)
    O->>DB: take the shipment lease, store the message
    O->>O: agent: clear yes, so plan the write
    O->>DB: commit outbox row with its Idempotency-Key
    O->>T: POST /reattempt
    T--xO: booked, but the response is lost
    O->>T: GET /shipments/{awb}
    T-->>O: already booked for that slot
    O->>DB: row done, confirmed by read-back
    O->>C: "Ho gaya ✅"
```

## Never book twice

The TMS sometimes saves a write and then drops the response. A plain retry would book a second attempt.

1. **Outbox.** The intended write is committed with its key before the first HTTP call, so a crash cannot forget it.
2. **Same key on every retry.** The TMS then replays its first answer. Its keys are shared by the whole account, so ours include the AWB, the action and a unique part.
3. **Read-back.** After a timeout or a 5xx we first read the shipment. If the change is there, we stop.
4. **One lease per shipment.** Two quick taps on "yes", the worker and the desk wait for each other.
5. **Batches.** "New address, and come tomorrow" is two writes. If the address is rejected, the delivery is not booked.
6. **Newer decisions win.** A write still waiting for the TMS is cancelled when the customer changes their mind.

If the TMS stays down, the row is parked. The customer is told that we will confirm shortly, and the worker finishes the write with the same key.

## Never act on a maybe

- Nothing is written until the customer says yes to a plan we read back. Any new detail means we read it back again.
- "Ok, let me ask my wife", "yes?" and "yes but not in the evening" are not a yes.
- An LLM label can never count as the yes. That check runs on the customer's own words.
- STOP is checked before anything else. Our block list is saved before we call the TMS, so STOP holds during an outage. It covers every shipment of that phone number.

## Data model

```mermaid
erDiagram
    Tenant ||--o{ Shipment : "TMS account"
    Tenant ||--o{ OptOut : "blocked phone hashes"
    Shipment ||--o{ Conversation : "one per failure"
    Conversation ||--o{ Message : ""
    Conversation ||--o{ LlmCall : "masked prompt, cost"
    Shipment ||--o{ WriteBack : "outbox"
    Shipment ||--o{ Event : "timeline"
```

The TMS owns the truth. `Shipment` is a copy, refreshed after every write, plus the lease. `Event` is the timeline shown in the console. `WriteBack` holds the key, status, number of tries and how the write was confirmed (`response`, `replay` or `readback`). `BrandConfig`, `Pincode` (a cache), `TmsCall` (the rate limiter) and `Lease` (one worker at a time) stand alone.

## Personal data

| Data | Stored | In logs | To an LLM |
|---|---|---|---|
| Phone | Encrypted, plus a keyed hash for lookups | Masked | Never |
| Address | In the database, for the desk | Not logged | Never: a message that may hold part of one is not sent at all |
| Name | In the database | Not logged | Replaced by a tag |
| TMS keys | Encrypted | Never | Never |

Known gap: addresses and chat text are not encrypted in the database. For production I would use disk or column encryption and a deletion schedule.

## Trade-offs

| Choice | Why | What it costs |
|---|---|---|
| Rules first, LLM optional | Same input, same result. Free, fast and testable. Only the few messages the rules cannot read leave our server, masked (voice calls are the exception: the sound goes to Groq to become text) | Every new phrasing is work: 88% right on unseen conversations. The rest mostly end in a question or with a person |
| Templates write every reply | Cannot promise a refund or invent a slot | Less natural than generated text |
| Ask for a yes every time | A wrong booking costs a courier trip | One more message for the customer |
| Polling, with the webhook as a hint | Karan said the webhook drops events | Up to 2 minutes of delay while busy, 10 when idle |
| Database as queue, lock and rate limiter | One thing to run, and it survives restarts | Good for one busy city, not for all of India |
| Server-rendered HTML, refreshed every 4 seconds | Small and easy to follow | More requests than a websocket |
| Wait up to about 80 seconds for the TMS inside a request | The hooks must answer after the write | Slow replies during an outage. Real WhatsApp would answer at once and confirm later |

## Limits, and what comes next

**First limit: TMS calls.** Thirty a minute for the account means about 6 to 10 rescues a minute. Background jobs use at most 18, so a waiting customer goes first. Before adding brands, ask for a higher limit or a bulk read.

**Before real customers**

1. Connect the WhatsApp Business API behind `orchestrator.send`, with approved templates for the first message.
2. Get delivered and returned statuses, so *rescued* can mean *delivered*.
3. Have native speakers review a sample of real chats each week, and add every miss to the eval.
4. Put the desk behind company login, and give the worker its own service.
