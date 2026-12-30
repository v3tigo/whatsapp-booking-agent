import unittest
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from whatsapp_booking_agent.availability import AvailabilityEngine
from whatsapp_booking_agent.models import Booking, BookingStatus, sample_config

TZ = ZoneInfo("Africa/Lagos")
# Sunday 4 Jan 2026, noon — booking for Monday 5 Jan onwards.
NOW = datetime(2026, 1, 4, 12, 0, tzinfo=TZ)
MONDAY = date(2026, 1, 5)
SATURDAY = date(2026, 1, 10)
SUNDAY = date(2026, 1, 11)


def booking(start_h, start_m=0, minutes=30, status=BookingStatus.CONFIRMED,
            day=MONDAY):
    start = datetime(day.year, day.month, day.day, start_h, start_m, tzinfo=TZ)
    return Booking(id="BK-TEST", customer_phone="2348000000001",
                   customer_name="Test Person", service_id="consultation",
                   start=start, end=start + timedelta(minutes=minutes),
                   status=status)


class AvailabilityTests(unittest.TestCase):
    def setUp(self):
        self.config = sample_config()
        self.engine = AvailabilityEngine(self.config)

    def times(self, service, day, bookings=(), now=NOW):
        return [s.strftime("%H:%M") for s in
                self.engine.slots_for_date(service, day, list(bookings), now)]

    def test_weekday_slots_respect_hours_and_lunch_break(self):
        slots = self.times("consultation", MONDAY)
        self.assertEqual(slots[0], "09:00")
        self.assertEqual(slots[-1], "16:30")  # 30-min service, closes 17:00
        self.assertIn("12:30", slots)         # ends exactly at lunch
        self.assertNotIn("13:00", slots)      # lunch break 13:00-14:00
        self.assertNotIn("13:30", slots)
        self.assertIn("14:00", slots)

    def test_closed_on_sunday_and_shorter_saturday(self):
        self.assertEqual(self.times("consultation", SUNDAY), [])
        saturday = self.times("consultation", SATURDAY)
        self.assertEqual(saturday[0], "10:00")
        self.assertEqual(saturday[-1], "13:30")

    def test_long_service_must_fit_before_close_and_break(self):
        slots = self.times("health_check", MONDAY)  # 60 minutes
        self.assertEqual(slots[-1], "16:00")
        self.assertIn("12:00", slots)       # 12:00-13:00 fits before lunch
        self.assertNotIn("12:30", slots)    # would run into lunch

    def test_minimum_notice_excludes_soon_slots(self):
        monday_8am = datetime(2026, 1, 5, 8, 0, tzinfo=TZ)
        slots = self.times("consultation", MONDAY, now=monday_8am)
        self.assertNotIn("09:00", slots)    # only 1h notice, minimum is 2h
        self.assertNotIn("09:30", slots)
        self.assertEqual(slots[0], "10:00")

    def test_past_date_and_beyond_max_advance_have_no_slots(self):
        self.assertEqual(self.times("consultation", date(2026, 1, 3)), [])
        too_far = NOW.date() + timedelta(days=self.config.max_advance_days + 1)
        self.assertEqual(self.times("consultation", too_far), [])

    def test_buffer_time_blocks_adjacent_slots(self):
        existing = [booking(10, 0)]  # 10:00-10:30, buffer 10 mins
        slots = self.times("consultation", MONDAY, existing)
        self.assertIn("09:00", slots)       # ends 09:30, buffer satisfied
        self.assertNotIn("09:30", slots)    # ends 10:00, no buffer gap
        self.assertNotIn("10:00", slots)    # the booking itself
        self.assertNotIn("10:30", slots)    # inside buffer after booking
        self.assertIn("11:00", slots)

    def test_cancelled_booking_does_not_block_slot(self):
        existing = [booking(10, 0, status=BookingStatus.CANCELLED)]
        self.assertIn("10:00", self.times("consultation", MONDAY, existing))

    def test_slots_are_timezone_aware_in_business_timezone(self):
        slots = self.engine.slots_for_date("consultation", MONDAY, [], NOW)
        self.assertEqual(str(slots[0].tzinfo), "Africa/Lagos")
        self.assertEqual(slots[0].utcoffset(), timedelta(hours=1))

    def test_next_available_date_skips_closed_sunday(self):
        nxt = self.engine.next_available_date(
            "consultation", [], NOW, from_day=SUNDAY)
        self.assertEqual(nxt, date(2026, 1, 12))  # Monday


if __name__ == "__main__":
    unittest.main()
