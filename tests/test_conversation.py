import itertools
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from whatsapp_booking_agent.conversation import BookingAgent, State
from whatsapp_booking_agent.models import (
    BookingStatus, InboundMessage, sample_config)

TZ = ZoneInfo("Africa/Lagos")
NOW = datetime(2026, 1, 4, 12, 0, tzinfo=TZ)  # Sunday; book Monday 5 Jan
PHONE = "2348000000000"


class ConversationTests(unittest.TestCase):
    def setUp(self):
        self.agent = BookingAgent(sample_config())
        self._ids = itertools.count(1)

    def send(self, text, phone=PHONE, message_id=None):
        mid = message_id or f"wamid.{next(self._ids)}"
        return self.agent.handle_message(
            InboundMessage(message_id=mid, from_phone=phone, text=text),
            now=NOW)

    def book_fully(self, phone=PHONE, slot="1", name="Adaeze Okafor"):
        self.send("Hi", phone)
        self.send("1", phone)               # General consultation
        self.send("2026-01-05", phone)      # Monday
        self.send(slot, phone)
        self.send(name, phone)
        return self.send("yes", phone)

    def test_full_booking_flow_creates_booking(self):
        replies = self.book_fully()
        self.assertEqual(len(self.agent.bookings), 1)
        booking = self.agent.bookings[0]
        self.assertEqual(booking.customer_name, "Adaeze Okafor")
        self.assertEqual(booking.start.strftime("%Y-%m-%d %H:%M"),
                         "2026-01-05 09:00")
        self.assertIn(booking.id, replies[0])
        self.assertIn("booking_created", self.agent.audit.event_types())
        self.assertIn("reminders_scheduled", self.agent.audit.event_types())

    def test_service_can_be_chosen_by_name_and_date_by_weekday(self):
        self.send("hello")
        reply = self.send("I need a follow-up visit please")
        self.assertIn("Follow-up", reply[0])
        reply = self.send("Monday")
        self.assertIn("Available times", reply[0])

    def test_confirm_no_creates_no_booking(self):
        self.send("Hi"); self.send("1"); self.send("tomorrow")
        self.send("1"); self.send("Adaeze Okafor")
        reply = self.send("no")
        self.assertEqual(self.agent.bookings, [])
        self.assertIn("nothing was booked", reply[0])

    def test_replayed_webhook_is_idempotent(self):
        self.send("Hi", message_id="wamid.dup")
        replay = self.send("Hi", message_id="wamid.dup")
        self.assertEqual(replay, [])  # no double-reply
        self.send("1"); self.send("2026-01-05"); self.send("1")
        self.send("Adaeze Okafor")
        self.send("yes", message_id="wamid.confirm")
        replay = self.send("yes", message_id="wamid.confirm")
        self.assertEqual(replay, [])
        self.assertEqual(len(self.agent.bookings), 1)  # no double-booking
        self.assertIn("duplicate_webhook_ignored",
                      self.agent.audit.event_types())

    def test_two_customers_racing_for_last_slot_only_one_wins(self):
        other = "2348000000009"
        for phone, name in ((PHONE, "Adaeze Okafor"), (other, "Bola Ade")):
            self.send("Hi", phone); self.send("1", phone)
            self.send("2026-01-05", phone); self.send("1", phone)  # 09:00
            self.send(name, phone)
        first = self.send("yes", PHONE)
        second = self.send("yes", other)
        self.assertIn("You're booked", first[0])
        self.assertIn("just taken", second[0])
        at_nine = [b for b in self.agent.bookings
                   if b.start.strftime("%H:%M") == "09:00"]
        self.assertEqual(len(at_nine), 1)

    def test_human_keyword_hands_off_and_book_restarts(self):
        reply = self.send("Can I talk to a human please?")
        self.assertIn("passing you to a member of our team", reply[0])
        self.assertEqual(self.agent.sessions[PHONE].state, State.HANDOFF)
        reply = self.send("hello?")
        self.assertIn("queue", reply[0])
        reply = self.send("book")
        self.assertIn("What would you like to book?", reply[0])

    def test_repeated_unrecognised_replies_fall_back_to_human(self):
        self.send("Hi")  # now choosing a service
        self.send("banana")
        self.send("purple monkey")
        reply = self.send("xyzzy")
        self.assertIn("passing you to a member of our team", reply[0])
        self.assertIn("human_handoff", self.agent.audit.event_types())

    def test_cancel_flow_cancels_and_frees_the_slot(self):
        self.book_fully()
        reply = self.send("cancel my appointment")
        self.assertIn("Cancel your", reply[0])
        reply = self.send("yes")
        self.assertIn("cancelled", reply[0])
        self.assertEqual(self.agent.bookings[0].status,
                         BookingStatus.CANCELLED)
        # The 09:00 slot is bookable again by someone else.
        self.book_fully(phone="2348000000007", name="Chidi Eze")
        confirmed = [b for b in self.agent.bookings
                     if b.status is BookingStatus.CONFIRMED]
        self.assertEqual(confirmed[0].start.strftime("%H:%M"), "09:00")

    def test_cancel_declined_keeps_booking(self):
        self.book_fully()
        self.send("cancel")
        reply = self.send("no")
        self.assertIn("stays as it is", reply[0])
        self.assertEqual(self.agent.bookings[0].status,
                         BookingStatus.CONFIRMED)

    def test_cancel_with_no_booking_is_graceful(self):
        reply = self.send("cancel my appointment")
        self.assertIn("can't find an upcoming appointment", reply[0])

    def test_reschedule_moves_booking_keeping_same_reference(self):
        self.book_fully()
        original_id = self.agent.bookings[0].id
        reply = self.send("reschedule please")
        self.assertIn("Which new day", reply[0])
        self.send("2026-01-06")   # Tuesday
        self.send("2")            # 09:30
        reply = self.send("yes")
        self.assertIn("rescheduled", reply[0])
        booking = self.agent.bookings[0]
        self.assertEqual(booking.id, original_id)
        self.assertEqual(booking.start.strftime("%Y-%m-%d %H:%M"),
                         "2026-01-06 09:30")
        self.assertEqual(len(self.agent.bookings), 1)

    def test_mid_flow_cancel_aborts_without_booking(self):
        self.send("Hi"); self.send("1")
        reply = self.send("cancel")
        self.assertIn("stopped that booking", reply[0])
        self.assertEqual(self.agent.bookings, [])

    def test_unavailable_date_suggests_next_available(self):
        self.send("Hi"); self.send("1")
        reply = self.send("2026-01-11")  # Sunday, closed
        self.assertIn("nothing available", reply[0])
        self.assertIn("Monday 12 January", reply[0])


if __name__ == "__main__":
    unittest.main()
