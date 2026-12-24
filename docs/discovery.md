# Discovery note: NDR rescue pilot

Sources: client brief, kick-off call, the 2,000-event feed, and tests against the TMS sandbox.

## Who is involved

| Person | Needs | What they said |
|---|---|---|
| Ritu, Head of Last-Mile Ops | Fewer returns, a number for finance | "How many we rescued, and what it costs per rescued shipment" |
| Fatima's desk, 40 people | See every chat, step in, no abuse to handle | "My team is told to just end politely" |
| Karan, TMS engineer | Nobody double-books | "Be careful with the write calls" |
| Customer | Their own language, few messages | Hinglish in the north, Tamil in Tamil Nadu |
| Brand | No promises made in its name | Billed Dellivery for a 10% discount the desk offered |
| Legal | No customer phones or addresses in third-party AI logs; STOP is final | |

## Today

A courier marks a failed attempt. The desk exports NDRs to a spreadsheet and phones people. It reaches about 35% of them, usually after the parcel is already marked for return. Each return costs the brand ₹150 to ₹200.

In the 2,000 events: not reachable 38%, address problem 23%, asked for later 14%, refused 13%, cash not ready 12%. So about **87% failed for a reason a chat can fix**. For 31% of customers the language is unknown, so the opener guesses from the city and then follows the customer.

## What success means

| Metric | Now | 4 weeks | How we measure it |
|---|---|---|---|
| RTO rate, pilot brands | 31% | under 24% | Final TMS status, against brands not in the pilot |
| Re-attempt success | unknown | over 70% | Delivered ÷ re-attempts we booked |
| Contacted within 30 min | not measured | over 95% in contact hours | Console |
| Median time to resolve | not measured | under 2 h | Console |
| Cost per rescue | not measured | under ₹10 | Console: messages + LLM |
| Double bookings, broken promises, messages after STOP | happened | 0 | Alerts, not averages |

**A limit we should say out loud:** the sandbox never reports "delivered". The console's *rescued* means a new delivery is booked and has not failed again. The first two rows need the TMS team to share final statuses.

## In scope for five days

1. Read NDRs by polling, with the webhook as a faster hint, because Karan said it drops events.
2. A chat in English, Hinglish, Hindi and Tamil that fixes slot, address or payment, or confirms a return. It reads the plan back before writing anything.
3. Write-backs that cannot double-book, with a timeline per shipment.
4. A console to watch, take over and measure.
5. STOP, masking and no-promise rules enforced in code, not in a prompt.

## Not in scope, and why

- **Real WhatsApp numbers:** business verification and template approval take longer than the pilot. The channel sits behind one function.
- **Phone calls to real numbers:** these need a telephony contract and TRAI registration. A browser voice call shows the idea.
- **Refunds, cancellations, order questions:** these belong to the brand. We hand over to a person.
- **Predicting which orders will fail:** this needs delivery history we do not have.

## Risks

| Risk | What we do |
|---|---|
| The TMS loses a response and we book twice | Save the write first, one key per change, read back before any retry |
| 30 TMS calls a minute allow about 6 to 10 rescues a minute | Waiting customers go before background jobs. Ask for a higher limit before adding brands |
| The agent misreads someone | Read back and wait for a yes. The timeline shows what was agreed |
| Customers do not answer on chat | Measure the reply rate in week 1. Below 40%, calls matter more than a better chat |
| Couriers mark fake attempts | Record "nobody came" claims for Ritu |

## Questions still open

1. Can we get delivered and returned statuses per AWB, daily?
2. Is contacting people from 8 am to 9 pm acceptable? We assumed so, and count the 30 minutes inside those hours.
3. Does STOP cover all brands? We assumed yes, by phone number.
