# WhatsApp Booking Agent 📅

**A WhatsApp-first appointment booking automation for clinics, salons, consultants and service businesses** — customers book, reschedule and cancel entirely inside WhatsApp, while the business gets double-booking protection, reminders, human handoff and a full audit trail.

> **Honest status:** this is a **working prototype built on sample data**, not a deployed client system. The booking logic, conversation state machine, availability engine and WhatsApp payload handling are real, tested code; the sample clinic, customers and phone numbers are fictional, and no real messages are sent. It is built to show exactly how I would implement this for a client, and to be a solid base to deploy from.

Built by **Daniel Kienabere-Kalada ([@v3tigo](https://github.com/v3tigo))** — final-year MBBS student and AI automation builder (n8n / Make / Zapier / Python).

---

## The problem

For many small clinics, salons and consultants — especially in Nigeria and similar markets — **WhatsApp *is* the front desk**. Bookings arrive as chat messages, get written in a notebook or spreadsheet, and break down in predictable ways:

- Two customers get promised the same slot (double-booking).
- Messages sent after hours wait until morning; the customer books elsewhere.
- No reminders → no-shows, and staff time burned on "please confirm you're coming" calls.
- Reschedules and cancellations get lost in the chat history.

This project automates that front desk: a structured booking conversation on WhatsApp, backed by a real availability engine, with a human always one keyword away.

## What it does

A customer messages the business number and is guided through:

```
Hi → choose service → choose date → choose time → name → confirm → ✅ booked
```

At any point they can type **cancel**, **reschedule**, or **human**. After booking, the system schedules **24-hour and 2-hour WhatsApp reminders** and scores **no-show risk** so staff know which bookings deserve an extra confirmation nudge.

## Features

- **Real WhatsApp Cloud API webhook parsing** — `entry/changes/value/messages` payloads normalised into clean inbound messages; delivery/read **status callbacks ignored safely** (never crash a webhook on a receipt); text, template-button and interactive list/button replies all supported; webhook verification handshake included.
- **Conversation state machine** — greeting → service → date → slot → name → confirm, plus cancel (with confirmation), reschedule (keeps the same booking reference), and human handoff by keyword *or* by low-confidence fallback (repeated unrecognised replies hand over to a person instead of looping).
- **Availability engine** — business hours per weekday, lunch breaks, per-service durations, buffer time between appointments, existing bookings, minimum booking notice, maximum advance window, fully **timezone-aware** (`zoneinfo`, sample config uses `Africa/Lagos`).
- **Double-booking prevention** — availability is re-checked at confirm time, not just when slots are offered, so two customers racing for the last slot can't both win (there's a test for exactly this).
- **Idempotency** — every WhatsApp message ID is processed at most once. Meta retries webhooks; a replayed webhook never double-books or double-replies.
- **Reminders** — 24h + 2h template-message reminders generated per booking (past-due reminders dropped automatically), with outbound payload builders for both free-form text and approved templates (required outside WhatsApp's 24-hour window).
- **Explainable no-show risk score** — transparent 0–100 heuristic with named factors (lead time, first-time customer, prior no-shows, weekend/early slots), used to prioritise reminder effort, never to refuse a booking.
- **Append-only audit log** — every message, booking, cancellation, reschedule, handoff and ignored duplicate recorded as JSONL-ready events.
- **Importable n8n workflow** — [`n8n/workflow.json`](n8n/workflow.json): Webhook → parse → IF (message vs status callback) → booking service → WhatsApp reply → Google Calendar event + reminder scheduling, with an error branch that alerts the team. Placeholder credentials only — no secrets.
- **Zero dependencies** — Python 3.11+ standard library only. No `pip install`, no API keys, runs offline.

## Architecture

```mermaid
flowchart TD
    A[Customer on WhatsApp] -->|message| B[Meta WhatsApp Cloud API]
    B -->|webhook POST| C[n8n Webhook trigger<br/>or any HTTPS endpoint]
    C --> D[whatsapp.py<br/>parse + normalise<br/>ignore status callbacks]
    D --> E{Message ID<br/>seen before?}
    E -->|yes — replay| F[Ignore + audit log]
    E -->|no| G[conversation.py<br/>state machine]
    G -->|needs slots| H[availability.py<br/>hours, breaks, buffers,<br/>existing bookings]
    G -->|book / cancel / reschedule| I[(Bookings store<br/>Calendar / CRM in production)]
    G -->|human / confused| J[Human handoff<br/>staff reply in WhatsApp]
    G --> K[reminders.py<br/>24h + 2h schedule<br/>no-show risk score]
    G --> L[whatsapp.py<br/>build text / template payload]
    L -->|POST /messages| B
    K -->|scheduled template message| B
    G --> M[audit.py<br/>append-only event log]
```

| Module | Responsibility |
|---|---|
| `whatsapp_booking_agent/models.py` | Domain models + illustrative sample config |
| `whatsapp_booking_agent/availability.py` | Slot generation and clash/buffer rules |
| `whatsapp_booking_agent/conversation.py` | State machine, intents, idempotency, booking finalisation |
| `whatsapp_booking_agent/whatsapp.py` | Cloud API webhook parsing, verification, outbound payloads |
| `whatsapp_booking_agent/reminders.py` | Reminder scheduling + no-show risk scoring |
| `whatsapp_booking_agent/audit.py` | Append-only audit event log (JSONL-ready) |
| `whatsapp_booking_agent/cli.py` | Offline demo + slot listing |
| `n8n/workflow.json` | Importable n8n workflow wiring it to WhatsApp/Calendar |
| `examples/` | Sample webhook payload, business config, bookings |
| `tests/` | 35 unit tests (availability, conversation, webhook, reminders) |

## Quickstart

Requires Python 3.11+. Nothing to install.

```bash
git clone https://github.com/v3tigo/whatsapp-booking-agent.git
cd whatsapp-booking-agent

# Simulate a full booking conversation (offline, sample data)
python -m whatsapp_booking_agent demo

# List available slots for a service on a date
python -m whatsapp_booking_agent slots --service consultation --date 2027-01-01

# Run the test suite
python -m unittest discover -s tests -v
```

## Sample demo output

Real output from `python -m whatsapp_booking_agent demo` (excerpt; booking reference is generated per run):

```text
=== WhatsApp booking demo — Sample Clinic (demo) ===
(simulated clock: Thursday 31 December 2026, 08:00 Africa/Lagos; sample data, no real messages sent)

Customer: Hi
Agent:    Hello! Welcome to Sample Clinic (demo). What would you like to book?

1. General consultation (30 mins)
2. Follow-up visit (15 mins)
3. Full health check (60 mins)

Reply with a number, or *human* to talk to our team.

Customer: 1
Agent:    General consultation (30 mins) — great.
Which day suits you? Reply with a date like *2027-01-01*, *tomorrow*, or a weekday like *Friday*. ...

Customer: 2027-01-01
Agent:    Available times on Friday 01 January:
1. 09:00
2. 09:30
...
8. 12:30
9. 14:00
...
Reply with the number of the time you want.

Customer: 1
Agent:    Friday 01 January at 09:00 it is. What name should I put on the booking?

Customer: Adaeze Okafor
Agent:    Please confirm: book *General consultation* (30 mins) on *Friday 01 January at 09:00* for Adaeze Okafor.
Reply *yes* to confirm or *no* to cancel.

Customer: yes
Agent:    You're booked, Adaeze Okafor! ✅
General consultation at Sample Clinic (demo)
📅 Friday 01 January at 09:00
Booking ref: BK-9C709186. We'll send a WhatsApp reminder before your appointment.
Reply *reschedule* or *cancel* if anything changes.

=== Scheduled reminders ===
- Thu 31 Dec 09:00  template=appointment_reminder_24h  params=['Adaeze Okafor', 'General consultation', 'Fri 01 Jan at 09:00', 'Sample Clinic (demo)']
- Fri 01 Jan 07:00  template=appointment_reminder_2h   params=['Adaeze Okafor', 'General consultation', 'Fri 01 Jan at 09:00', 'Sample Clinic (demo)']

=== No-show risk: 25/100 (low) ===
- base rate (+10)
- first-time customer, no visit history (+15)
```

Note the lunch break in the slot list: nothing is offered at 13:00–14:00, and the last morning slot (12:30) ends exactly as the break starts.

## How this maps to a real deployment

The prototype deliberately keeps the *logic* (the hard part) separate from the *plumbing* (credentials, hosting, storage). For a client, I would wire it up like this:

| Piece | Prototype | Production deployment |
|---|---|---|
| Inbound messages | `parse_webhook()` on sample payloads | Meta WhatsApp Cloud API webhook → **n8n** Webhook node (workflow included) or a small HTTPS service; verify token + signature |
| Conversation logic | `BookingAgent` in memory | Same code behind an HTTP endpoint (or ported to n8n Code nodes for a no-code-maintainable setup); session state in Redis/Postgres |
| Bookings storage | In-memory list | **Google Calendar** (one calendar per staff member/room) and/or CRM (HubSpot, Airtable, Google Sheets) as the system of record; availability reads busy times from there |
| Outbound replies | Payload builders | POST to `graph.facebook.com/v21.0/{phone-number-id}/messages` via n8n HTTP node with the business's own token in n8n credentials |
| Reminders | Generated schedule | Rows in a DB/CRM + scheduled n8n workflow sending **approved template messages** at 24h/2h (required outside the 24h customer-service window) |
| Human handoff | State + audit event | Notify staff (Slack/email/CRM task), pause automation for that customer, staff reply from WhatsApp Business inbox |
| Make / Zapier variant | — | Same design: webhook trigger → router → HTTP call to booking logic → WhatsApp/Calendar modules; the state machine and availability rules are the reusable core |

Multi-staff businesses (e.g. three clinicians, two salon chairs) extend naturally: availability becomes "any resource free for this service", and the booking records which resource was assigned.

## Reliability & safety notes

- **Idempotent by message ID** — webhook retries are a fact of life with Meta; replays are logged and ignored.
- **Confirm-time re-check** — slots are re-validated when the customer confirms, closing the race between two customers picking the same time.
- **Humans stay in control** — keyword handoff, low-confidence fallback, and an error branch in the n8n workflow that alerts the team rather than leaving a customer hanging.
- **No professional advice** — the agent only books, reschedules and cancels. Anything clinical (or legal/financial, for other business types) is routed to a human. This matters especially in healthcare settings.
- **No secrets in the repo** — the n8n workflow contains placeholder credential references only; real tokens belong in n8n credentials / environment variables.
- **Auditability** — every state change is an append-only event, so "what did the bot tell this customer?" is always answerable.
- **Privacy** — in production, store only what's needed to run appointments, respect WhatsApp's messaging policies and opt-in rules, and keep health details out of chat where possible.

## Tests

35 unit tests, standard-library `unittest`, no network:

```bash
python -m unittest discover -s tests -v
```

Coverage highlights: lunch-break/closing-time edges, buffer-time clashes, minimum notice, max-advance window, closed days, timezone awareness, full booking flow, cancel/reschedule, human handoff, low-confidence fallback, webhook replay idempotency, the two-customers-one-slot race, status-callback handling, reminder cut-offs, and risk-score factors. CI runs the suite plus the demo on Python 3.11 and 3.12 on every push ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)).

## Roadmap

- [ ] Interactive WhatsApp list/button messages for service and slot selection (parsing already supported)
- [ ] Multi-resource availability (multiple clinicians/chairs/rooms)
- [ ] Google Calendar + Airtable/HubSpot sync adapters
- [ ] Deposit/payment link step for high no-show-risk bookings (e.g. Paystack/Flutterwave)
- [ ] Waitlist: offer freed slots automatically when someone cancels
- [ ] Optional LLM intent layer for free-text requests, with the deterministic state machine as the safety net
- [ ] Admin summary: daily digest of bookings, cancellations and high-risk appointments to the owner

## Licence

MIT — see [LICENSE](LICENSE).

---

*Part of my automation portfolio. I build practical AI/workflow automations with n8n, Make, Zapier and Python — especially for healthcare and service businesses. Open to entry-level automation roles and freelance projects.*
