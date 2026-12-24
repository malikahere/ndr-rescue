# Discovery note: NDR rescue pilot

Sources: client brief, kick-off call, the 2,000-event feed, and tests against the TMS sandbox.

## Who is involved

| Person | Needs | What they said |
|---|---|---|
| Ritu, Head of Last-Mile Ops | Fewer returns, a number for finance | "How many we rescued, and what it costs per rescued shipment" |
| Fatima's desk, 40 people in Gurugram | See every chat, step in, no abuse to deal with | "My team is told to just end politely" |
| Karan, TMS engineer | Nobody breaks the TMS or double-books | "Be careful with the write calls" |
| Customer | Their own language, one message, not ten | Hinglish in the north, Tamil in Tamil Nadu, Hindi script for older customers |
| Courier | One clear stop per parcel | Penalised when a shipment appears twice |
| Brand | No promises made in its name | Billed Dellivery for a 10% discount the desk offered |
| Legal | No customer phones or addresses in third-party AI logs. STOP is final | |

## Today

A courier marks a failed attempt. The desk exports NDRs to a spreadsheet and phones people. It reaches about 35% of them, usually after the parcel is already marked for return. Each return costs the brand ₹150 to ₹200.

What the 2,000 events show: not reachable 38%, address problem 23%, asked for later 14%, refused 13%, cash not ready 12%. So about **87% failed for a reason a chat can fix**. The language is unknown for about 31% of customers, so the opener has to guess from the city and then follow the customer.

## What success means

| Metric | Now | 4 weeks | How we measure it |
|---|---|---|---|
| RTO rate, pilot brands | 31% | under 24% | Final TMS status, against brands not in the pilot |
| Re-attempt success | unknown | over 70% | Delivered ÷ re-attempts we booked |
| Contacted within 30 min | not measured; 35% are ever reached | over 95% in contact hours | Console |
| Median time to resolve | not measured | under 2 h | Console |
| Cost per rescue | not measured | under ₹10 | Console: messages + LLM |
| Double bookings, broken promises, messages after STOP | happened | 0 | Alerts, not averages |

**A limit we should say out loud:** the sandbox never reports "delivered". The console's *rescued* means the customer confirmed a way forward and the TMS has it. It is a leading indicator. The first two rows need the TMS team to share final statuses.

## In scope for five days

1. Read NDRs by polling, with the webhook as a faster hint, because Karan said it drops events.
2. A WhatsApp-style chat in English, Hinglish, Hindi and Tamil that fixes slot, address or payment, or confirms a return. It reads the plan back before writing anything.
3. Write-backs that cannot double-book, with a timeline per shipment.
4. A console to watch, take over and measure.
5. STOP, PII masking and no-promise rules enforced in code, not in a prompt.

## Not in scope, and why

- **Real WhatsApp numbers.** Business verification and template approval take longer than the pilot. The chat sits behind one `send` function, so the channel can be swapped.
- **Phone calls to a real number.** There is a browser voice call as a demo. A telephony vendor needs a contract and TRAI registration.
- **Refunds, cancellations, order questions.** These belong to the brand. We point people to a person.
- **Predicting which orders will fail.** Useful later; it needs delivered/returned history we do not have.

## Risks

| Risk | What we do |
|---|---|
| The TMS loses a response and we book twice | Outbox, one idempotency key per change, and a read-back before any retry |
| 30 TMS calls a minute is a **hard ceiling**: at 3 to 5 calls per rescue, one key handles about 6 to 10 rescues a minute | Waiting customers go before background jobs. Ask Karan for a higher limit before adding brands |
| The agent misreads someone and books the wrong slot | Always read back and wait for a yes. The timeline shows exactly what was agreed |
| Customers think it is a scam | Name the brand and item, never ask for an OTP, offer a person |
| "Reachable on chat" is an assumption | Measure the reply rate in week 1. If it is below 40%, calls matter more than a better chat |
| Couriers mark fake attempts | The agent records "nobody came" claims. Ritu should see them by courier |

## Questions still open

1. Can we get delivered and returned statuses per AWB, daily?
2. Is contacting people between 8 am and 9 pm acceptable? We assumed so. A night-time failure waits until morning, so "30 minutes" is counted in contact hours.
3. Does STOP cover all brands? We assumed yes, by phone number.
4. After a return is confirmed, may a customer still change their mind? The TMS allows it, so we do too.
