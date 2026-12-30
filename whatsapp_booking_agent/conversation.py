"""Conversation state machine for WhatsApp appointment booking.

Flow::

    IDLE --(hi / book)--> CHOOSE_SERVICE --> CHOOSE_DATE --> CHOOSE_SLOT
        --> ENTER_NAME --> CONFIRM --(yes)--> booking created, back to IDLE

Side intents available from (almost) any state:
- "human" / "agent" / "talk to someone"  -> HANDOFF
- "cancel"     -> cancel upcoming booking (with confirmation) or abort flow
- "reschedule" -> move an upcoming booking to a new date/slot
- repeated unrecognised replies          -> HANDOFF (low-confidence fallback)

Reliability rules:
- Idempotency: a WhatsApp message ID is processed at most once. Meta
  retries webhooks; a replay must never double-book or double-reply.
- Double-booking prevention: availability is re-checked at confirm
  time, not just when slots were offered, so two customers racing for
  the last slot cannot both win.
- The agent only books appointments. It never gives medical (or other
  professional) advice — anything off-script goes to a human.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import Enum

from .audit import AuditLog
from .availability import AvailabilityEngine
from .models import Booking, BookingStatus, BusinessConfig, InboundMessage
from .reminders import no_show_risk, schedule_reminders

HANDOFF_KEYWORDS = ("human", "agent", "talk to someone", "real person",
                    "customer care", "receptionist", "staff")
GREETING_KEYWORDS = ("hi", "hello", "hey", "book", "appointment",
                     "schedule", "start", "menu")
YES_WORDS = {"yes", "y", "confirm", "ok", "okay", "correct", "sure"}
NO_WORDS = {"no", "n", "nope", "wrong"}
MAX_FAILURES = 2  # unrecognised replies in a row before human handoff
MAX_SLOTS_SHOWN = 12

WEEKDAYS = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
            "friday": 4, "saturday": 5, "sunday": 6}


class State(str, Enum):
    IDLE = "idle"
    CHOOSE_SERVICE = "choose_service"
    CHOOSE_DATE = "choose_date"
    CHOOSE_SLOT = "choose_slot"
    ENTER_NAME = "enter_name"
    CONFIRM = "confirm"
    CANCEL_CONFIRM = "cancel_confirm"
    HANDOFF = "handoff"


@dataclass
class Session:
    phone: str
    state: State = State.IDLE
    service_id: str | None = None
    chosen_date: date | None = None
    offered_slots: list[datetime] = field(default_factory=list)
    chosen_slot: datetime | None = None
    customer_name: str | None = None
    failures: int = 0
    rescheduling_booking_id: str | None = None
    cancelling_booking_id: str | None = None

    def reset_flow(self) -> None:
        self.state = State.IDLE
        self.service_id = None
        self.chosen_date = None
        self.offered_slots = []
        self.chosen_slot = None
        self.customer_name = None
        self.failures = 0
        self.rescheduling_booking_id = None
        self.cancelling_booking_id = None


class BookingAgent:
    """Stateful agent for one business. One instance serves all customers;

    per-customer state lives in ``sessions`` keyed by phone number.
    In production this state would live in Redis/a database and bookings
    in Google Calendar or a CRM — see README "Real deployment" section.
    """

    def __init__(self, config: BusinessConfig,
                 bookings: list[Booking] | None = None) -> None:
        self.config = config
        self.availability = AvailabilityEngine(config)
        self.bookings: list[Booking] = list(bookings or [])
        self.sessions: dict[str, Session] = {}
        self.audit = AuditLog()
        self._processed_message_ids: set[str] = set()

    # -- public API ---------------------------------------------------------

    def handle_message(self, message: InboundMessage,
                       now: datetime) -> list[str]:
        """Process one inbound message; return reply texts to send."""
        if message.message_id and message.message_id in self._processed_message_ids:
            self.audit.record("duplicate_webhook_ignored", at=now,
                              message_id=message.message_id,
                              phone=message.from_phone)
            return []
        if message.message_id:
            self._processed_message_ids.add(message.message_id)

        session = self.sessions.setdefault(
            message.from_phone, Session(phone=message.from_phone))
        text = message.text.strip()
        lowered = text.lower()
        self.audit.record("message_received", at=now, phone=message.from_phone,
                          state=session.state.value, text=text)

        # Human handoff wins over everything except an explicit restart.
        if session.state is State.HANDOFF:
            if any(k in lowered for k in ("book", "restart", "start again")):
                session.reset_flow()
                return [self._service_menu(session)]
            return ["You're in the queue for a member of our team — "
                    "they'll reply here shortly. Type *book* if you'd "
                    "like to use the automated booking instead."]
        if any(k in lowered for k in HANDOFF_KEYWORDS):
            return [self._handoff(session, now, "customer requested a human")]

        # Cancel / reschedule intents (only meaningful from IDLE; mid-flow
        # "cancel" simply aborts the flow).
        if "reschedule" in lowered or "move my" in lowered:
            return self._start_reschedule(session, now)
        if "cancel" in lowered and session.state is not State.CANCEL_CONFIRM:
            if session.state is State.IDLE:
                return self._start_cancel(session, now)
            session.reset_flow()
            self.audit.record("flow_aborted", at=now, phone=session.phone)
            return ["No problem, I've stopped that booking. "
                    "Type *book* whenever you're ready."]

        handler = {
            State.IDLE: self._handle_idle,
            State.CHOOSE_SERVICE: self._handle_service,
            State.CHOOSE_DATE: self._handle_date,
            State.CHOOSE_SLOT: self._handle_slot,
            State.ENTER_NAME: self._handle_name,
            State.CONFIRM: self._handle_confirm,
            State.CANCEL_CONFIRM: self._handle_cancel_confirm,
        }[session.state]
        return handler(session, text, lowered, now, message)

    def upcoming_booking_for(self, phone: str,
                             now: datetime) -> Booking | None:
        upcoming = [b for b in self.bookings
                    if b.customer_phone == phone
                    and b.status is BookingStatus.CONFIRMED
                    and b.start > now]
        return min(upcoming, key=lambda b: b.start) if upcoming else None

    # -- state handlers -----------------------------------------------------

    def _handle_idle(self, session, text, lowered, now, message):
        if any(re.search(rf"\b{re.escape(k)}\b", lowered)
               for k in GREETING_KEYWORDS):
            session.failures = 0
            return [self._service_menu(session)]
        return [self._unrecognised(
            session, now,
            f"Hello! Welcome to {self.config.name}. I can book, "
            "reschedule or cancel an appointment — type *book* to start, "
            "or *human* to talk to our team.")]

    def _handle_service(self, session, text, lowered, now, message):
        services = list(self.config.services.values())
        chosen = None
        if lowered.isdigit() and 1 <= int(lowered) <= len(services):
            chosen = services[int(lowered) - 1]
        else:
            for svc in services:
                if svc.name.lower() in lowered or svc.id.replace("_", " ") in lowered:
                    chosen = svc
                    break
        if chosen is None:
            return [self._unrecognised(session, now,
                                       "Please reply with the number of the "
                                       "service you'd like.\n\n"
                                       + self._service_list())]
        session.failures = 0
        session.service_id = chosen.id
        session.state = State.CHOOSE_DATE
        nxt = self.availability.next_available_date(chosen.id, self.bookings, now)
        hint = (f" The next available day is {nxt:%A %d %B}."
                if nxt else "")
        return [f"{chosen.name} ({chosen.duration_minutes} mins) — great.\n"
                f"Which day suits you? Reply with a date like "
                f"*{(now.date() + timedelta(days=1)):%Y-%m-%d}*, "
                f"*tomorrow*, or a weekday like *Friday*.{hint}"]

    def _handle_date(self, session, text, lowered, now, message):
        day = self._parse_date(lowered, now)
        if day is None:
            return [self._unrecognised(
                session, now,
                "I couldn't read that date. Please use YYYY-MM-DD "
                "(e.g. 2026-01-15), *tomorrow*, or a weekday name.")]
        # When rescheduling, the customer's own current booking must not
        # block the slots offered back to them.
        others = [b for b in self.bookings
                  if b.id != session.rescheduling_booking_id]
        slots = self.availability.slots_for_date(
            session.service_id, day, others, now)
        if not slots:
            nxt = self.availability.next_available_date(
                session.service_id, others, now,
                from_day=day + timedelta(days=1))
            suggestion = (f" The next day with availability is {nxt:%A %d %B}."
                          if nxt else "")
            return [f"Sorry, there's nothing available on {day:%A %d %B}."
                    f"{suggestion} Please choose another day."]
        session.failures = 0
        session.chosen_date = day
        session.offered_slots = slots[:MAX_SLOTS_SHOWN]
        session.state = State.CHOOSE_SLOT
        lines = [f"Available times on {day:%A %d %B}:"]
        lines += [f"{i}. {slot:%H:%M}"
                  for i, slot in enumerate(session.offered_slots, 1)]
        lines.append("Reply with the number of the time you want.")
        return ["\n".join(lines)]

    def _handle_slot(self, session, text, lowered, now, message):
        chosen = None
        if lowered.isdigit() and 1 <= int(lowered) <= len(session.offered_slots):
            chosen = session.offered_slots[int(lowered) - 1]
        else:
            for slot in session.offered_slots:
                if lowered in (slot.strftime("%H:%M"), slot.strftime("%I:%M %p").lower()):
                    chosen = slot
                    break
        if chosen is None:
            return [self._unrecognised(session, now,
                                       "Please reply with the number of one "
                                       "of the times listed above.")]
        session.failures = 0
        session.chosen_slot = chosen
        if session.rescheduling_booking_id:
            session.state = State.CONFIRM
            return [self._confirmation_summary(session)]
        session.state = State.ENTER_NAME
        return [f"{chosen:%A %d %B at %H:%M} it is. "
                "What name should I put on the booking?"]

    def _handle_name(self, session, text, lowered, now, message):
        name = text.strip(" .")
        if len(name) < 2 or not any(c.isalpha() for c in name):
            return [self._unrecognised(session, now,
                                       "Please send the full name for the booking.")]
        session.failures = 0
        session.customer_name = name.title()
        session.state = State.CONFIRM
        return [self._confirmation_summary(session)]

    def _handle_confirm(self, session, text, lowered, now, message):
        if lowered in NO_WORDS:
            session.reset_flow()
            return ["No problem — nothing was booked. "
                    "Type *book* to start again."]
        if lowered not in YES_WORDS:
            return [self._unrecognised(session, now,
                                       "Please reply *yes* to confirm or "
                                       "*no* to cancel this booking.")]
        return [self._finalise_booking(session, now, message)]

    def _handle_cancel_confirm(self, session, text, lowered, now, message):
        if lowered in YES_WORDS:
            booking = self._booking_by_id(session.cancelling_booking_id)
            session.reset_flow()
            if booking and booking.status is BookingStatus.CONFIRMED:
                booking.status = BookingStatus.CANCELLED
                self.audit.record("booking_cancelled", at=now,
                                  booking_id=booking.id, phone=session.phone)
                return [f"Done — your appointment on "
                        f"{booking.start:%A %d %B at %H:%M} is cancelled. "
                        "Type *book* to rebook "
                        "any time."]
            return ["That appointment was already cancelled."]
        session.reset_flow()
        return ["Okay, your appointment stays as it is."]

    # -- flows ---------------------------------------------------------------

    def _start_cancel(self, session, now) -> list[str]:
        booking = self.upcoming_booking_for(session.phone, now)
        if booking is None:
            return ["I can't find an upcoming appointment for this number. "
                    "Type *book* to make one, or *human* for help."]
        session.cancelling_booking_id = booking.id
        session.state = State.CANCEL_CONFIRM
        service = self.config.services.get(booking.service_id)
        name = service.name if service else booking.service_id
        return [f"Cancel your {name} on {booking.start:%A %d %B at %H:%M}? "
                "Reply *yes* to cancel or *no* to keep it."]

    def _start_reschedule(self, session, now) -> list[str]:
        booking = self.upcoming_booking_for(session.phone, now)
        if booking is None:
            return ["I can't find an upcoming appointment for this number "
                    "to reschedule. Type *book* to make one."]
        session.reset_flow()
        session.rescheduling_booking_id = booking.id
        session.service_id = booking.service_id
        session.customer_name = booking.customer_name
        session.state = State.CHOOSE_DATE
        self.audit.record("reschedule_started", at=now,
                          booking_id=booking.id, phone=session.phone)
        return [f"Of course — your current appointment is "
                f"{booking.start:%A %d %B at %H:%M}. Which new day "
                "would you like? Reply with a date like "
                f"*{(now.date() + timedelta(days=1)):%Y-%m-%d}* or *tomorrow*."]

    def _finalise_booking(self, session, now, message) -> str:
        service = self.config.service(session.service_id)
        start = session.chosen_slot
        end = start + timedelta(minutes=service.duration_minutes)

        # Exclude the booking being rescheduled from the clash check, then
        # re-verify availability *now* — the slot may have been taken
        # while this customer was typing their name.
        others = [b for b in self.bookings
                  if b.id != session.rescheduling_booking_id]
        if not self.availability.is_slot_available(
                service.id, start, others, now):
            session.state = State.CHOOSE_DATE
            session.chosen_slot = None
            self.audit.record("slot_taken_at_confirm", at=now,
                              phone=session.phone, slot=start.isoformat())
            return ("Sorry — that time was just taken by someone else. "
                    "Which day would you like instead?")

        if session.rescheduling_booking_id:
            booking = self._booking_by_id(session.rescheduling_booking_id)
            old_start = booking.start
            booking.start, booking.end = start, end
            booking.status = BookingStatus.CONFIRMED
            self.audit.record("booking_rescheduled", at=now,
                              booking_id=booking.id,
                              old_start=old_start.isoformat(),
                              new_start=start.isoformat())
            verb = "rescheduled"
        else:
            booking = Booking(
                id=f"BK-{uuid.uuid4().hex[:8].upper()}",
                customer_phone=session.phone,
                customer_name=session.customer_name or "Customer",
                service_id=service.id,
                start=start, end=end,
                created_at=now,
                source_message_id=message.message_id or None,
            )
            self.bookings.append(booking)
            self.audit.record("booking_created", at=now,
                              booking_id=booking.id, phone=session.phone,
                              service_id=service.id,
                              start=start.isoformat())
            verb = "booked"

        reminders = schedule_reminders(booking, self.config, now)
        risk = no_show_risk(booking, now)
        self.audit.record("reminders_scheduled", at=now,
                          booking_id=booking.id, count=len(reminders),
                          no_show_risk=risk["score"])
        session.reset_flow()
        reminder_note = (
            " We'll send a WhatsApp reminder before your appointment."
            if reminders else "")
        return (f"You're {verb}, {booking.customer_name}! ✅\n"
                f"{service.name} at {self.config.name}\n"
                f"📅 {start:%A %d %B at %H:%M}\n"
                f"Booking ref: {booking.id}.{reminder_note}\n"
                "Reply *reschedule* or *cancel* if anything changes.")

    # -- helpers --------------------------------------------------------------

    def _service_list(self) -> str:
        lines = []
        for i, svc in enumerate(self.config.services.values(), 1):
            lines.append(f"{i}. {svc.name} ({svc.duration_minutes} mins)")
        return "\n".join(lines)

    def _service_menu(self, session) -> str:
        session.state = State.CHOOSE_SERVICE
        return (f"Hello! Welcome to {self.config.name}. "
                "What would you like to book?\n\n"
                + self._service_list()
                + "\n\nReply with a number, or *human* to talk to our team.")

    def _confirmation_summary(self, session) -> str:
        service = self.config.service(session.service_id)
        action = "move your appointment to" if session.rescheduling_booking_id \
            else "book"
        return (f"Please confirm: {action} *{service.name}* "
                f"({service.duration_minutes} mins) on "
                f"*{session.chosen_slot:%A %d %B at %H:%M}*"
                + (f" for {session.customer_name}"
                   if session.customer_name else "")
                + ".\nReply *yes* to confirm or *no* to cancel.")

    def _handoff(self, session, now, reason: str) -> str:
        session.state = State.HANDOFF
        self.audit.record("human_handoff", at=now, phone=session.phone,
                          reason=reason)
        return ("Of course — I'm passing you to a member of our team. "
                "They'll reply here shortly. (For anything urgent, "
                "please call the business directly.)")

    def _unrecognised(self, session, now, retry_message: str) -> str:
        """Low-confidence fallback: retry once, then hand to a human."""
        session.failures += 1
        if session.failures > MAX_FAILURES:
            return self._handoff(session, now,
                                 "repeated unrecognised replies")
        return retry_message

    def _booking_by_id(self, booking_id: str | None) -> Booking | None:
        return next((b for b in self.bookings if b.id == booking_id), None)

    def _parse_date(self, lowered: str, now: datetime) -> date | None:
        today = now.astimezone(self.availability.tz).date()
        if "today" in lowered:
            return today
        if "tomorrow" in lowered:
            return today + timedelta(days=1)
        match = re.search(r"(\d{4})-(\d{2})-(\d{2})", lowered)
        if match:
            try:
                return date(int(match[1]), int(match[2]), int(match[3]))
            except ValueError:
                return None
        match = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", lowered)
        if match:  # DD/MM/YYYY
            try:
                return date(int(match[3]), int(match[2]), int(match[1]))
            except ValueError:
                return None
        for name, weekday in WEEKDAYS.items():
            if name in lowered:
                delta = (weekday - today.weekday()) % 7
                return today + timedelta(days=delta or 7)  # next such day
        return None
