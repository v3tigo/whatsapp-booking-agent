"""Command-line demo: a full simulated booking, offline, no API keys.

    python -m whatsapp_booking_agent demo
    python -m whatsapp_booking_agent slots --service consultation --date 2026-01-15
"""

from __future__ import annotations

import argparse
import json
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .availability import AvailabilityEngine
from .conversation import BookingAgent
from .models import InboundMessage, sample_config
from .reminders import no_show_risk, schedule_reminders
from .whatsapp import build_template_message, build_text_message

DEMO_PHONE = "2348000000000"  # fictional sample number


def _demo_now(config) -> datetime:
    """A fixed-feeling 'now': today at 08:00 in the business timezone."""
    tz = ZoneInfo(config.timezone)
    return datetime.combine(datetime.now(tz).date(), time(8, 0), tzinfo=tz)


def run_demo() -> int:
    config = sample_config()
    agent = BookingAgent(config)
    now = _demo_now(config)

    # Pick the next day that actually has slots, so the demo works on
    # any weekday (including Sundays, when the sample clinic is closed).
    engine = AvailabilityEngine(config)
    booking_day = engine.next_available_date(
        "consultation", agent.bookings, now,
        from_day=now.date() + timedelta(days=1))

    script = [
        "Hi",
        "1",                                   # General consultation
        booking_day.isoformat(),               # chosen date
        "1",                                   # first available slot
        "Adaeze Okafor",                       # fictional sample customer
        "yes",                                 # confirm
    ]

    print(f"=== WhatsApp booking demo — {config.name} ===")
    print(f"(simulated clock: {now:%A %d %B %Y, %H:%M} {config.timezone}; "
          "sample data, no real messages sent)\n")

    for i, text in enumerate(script, 1):
        print(f"Customer: {text}")
        replies = agent.handle_message(
            InboundMessage(message_id=f"wamid.demo{i}",
                           from_phone=DEMO_PHONE, text=text),
            now=now,
        )
        for reply in replies:
            print(f"Agent:    {reply}\n")

    booking = agent.bookings[-1]
    print("=== Resulting booking ===")
    print(json.dumps(booking.to_dict(), indent=2))

    reminders = schedule_reminders(booking, config, now)
    print("\n=== Scheduled reminders ===")
    for reminder in reminders:
        print(f"- {reminder.send_at:%a %d %b %H:%M}  "
              f"template={reminder.template_name}  params={list(reminder.parameters)}")

    risk = no_show_risk(booking, now)
    print(f"\n=== No-show risk: {risk['score']}/100 ({risk['level']}) ===")
    for factor in risk["factors"]:
        print(f"- {factor}")

    print("\n=== Example outbound WhatsApp payloads ===")
    print(json.dumps(build_text_message(DEMO_PHONE, "You're booked! ✅"),
                     indent=2))
    if reminders:
        r = reminders[0]
        print(json.dumps(build_template_message(
            r.to_phone, r.template_name, r.parameters), indent=2))

    print(f"\nAudit events recorded: {len(agent.audit.events)} "
          f"({', '.join(agent.audit.event_types())})")
    return 0


def run_slots(service: str, day_str: str) -> int:
    config = sample_config()
    engine = AvailabilityEngine(config)
    day = date.fromisoformat(day_str)
    now = _demo_now(config)
    slots = engine.slots_for_date(service, day, [], now)
    if not slots:
        print(f"No slots for {service} on {day} "
              f"(closed, fully booked, or outside the booking window).")
        return 0
    print(f"{service} on {day:%A %d %B %Y}:")
    for slot in slots:
        print(f"  {slot:%H:%M}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="whatsapp_booking_agent",
        description="WhatsApp-first appointment booking automation (prototype).")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("demo", help="simulate a full booking conversation")
    slots = sub.add_parser("slots", help="list available slots for a date")
    slots.add_argument("--service", default="consultation")
    slots.add_argument("--date", required=True, help="YYYY-MM-DD")
    args = parser.parse_args(argv)

    if args.command == "slots":
        return run_slots(args.service, args.date)
    return run_demo()  # default: demo
