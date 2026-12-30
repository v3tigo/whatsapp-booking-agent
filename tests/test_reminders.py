import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from whatsapp_booking_agent.models import Booking, BookingStatus, sample_config
from whatsapp_booking_agent.reminders import no_show_risk, schedule_reminders

TZ = ZoneInfo("Africa/Lagos")
START = datetime(2026, 1, 12, 9, 0, tzinfo=TZ)  # Monday 09:00


def make_booking(start=START, status=BookingStatus.CONFIRMED):
    return Booking(id="BK-TEST", customer_phone="2348000000000",
                   customer_name="Adaeze Okafor",
                   service_id="consultation", start=start,
                   end=start + timedelta(minutes=30), status=status)


class ReminderTests(unittest.TestCase):
    def setUp(self):
        self.config = sample_config()

    def test_both_reminders_when_booked_well_ahead(self):
        now = START - timedelta(days=3)
        reminders = schedule_reminders(make_booking(), self.config, now)
        self.assertEqual([r.template_name for r in reminders],
                         ["appointment_reminder_24h",
                          "appointment_reminder_2h"])
        self.assertEqual(reminders[0].send_at, START - timedelta(hours=24))
        self.assertEqual(reminders[1].send_at, START - timedelta(hours=2))

    def test_past_reminders_are_dropped(self):
        # Booked 3 hours ahead: only the 2h reminder is still in future.
        reminders = schedule_reminders(
            make_booking(), self.config, START - timedelta(hours=3))
        self.assertEqual([r.template_name for r in reminders],
                         ["appointment_reminder_2h"])
        # Booked 1 hour ahead: no reminders (confirmation is the reminder).
        reminders = schedule_reminders(
            make_booking(), self.config, START - timedelta(hours=1))
        self.assertEqual(reminders, [])

    def test_cancelled_booking_gets_no_reminders(self):
        reminders = schedule_reminders(
            make_booking(status=BookingStatus.CANCELLED),
            self.config, START - timedelta(days=3))
        self.assertEqual(reminders, [])


class NoShowRiskTests(unittest.TestCase):
    def test_first_time_customer_booked_far_ahead_scores_higher(self):
        now = START - timedelta(days=10)
        risk = no_show_risk(make_booking(), now)
        self.assertGreaterEqual(risk["score"], 45)
        self.assertTrue(any("first-time" in f for f in risk["factors"]))
        self.assertTrue(any("days ahead" in f for f in risk["factors"]))

    def test_loyal_customer_scores_lower_than_first_timer(self):
        now = START - timedelta(days=1)
        first = no_show_risk(make_booking(), now)
        loyal = no_show_risk(make_booking(), now, prior_completed=5)
        self.assertLess(loyal["score"], first["score"])
        self.assertEqual(loyal["level"], "low")

    def test_prior_no_shows_raise_score_and_it_is_capped(self):
        saturday = datetime(2026, 1, 10, 8, 0, tzinfo=TZ)
        risk = no_show_risk(make_booking(start=saturday),
                            saturday - timedelta(days=14),
                            prior_no_shows=5)
        self.assertLessEqual(risk["score"], 100)
        self.assertEqual(risk["level"], "high")
        self.assertTrue(any("no-show" in f for f in risk["factors"]))


if __name__ == "__main__":
    unittest.main()
