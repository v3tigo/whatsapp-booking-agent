"""Reminder scheduling and explainable no-show risk scoring."""

from __future__ import annotations

from datetime import datetime, timedelta

from .models import Booking, BookingStatus, BusinessConfig, Reminder

REMINDER_OFFSETS = (
    (timedelta(hours=24), "appointment_reminder_24h"),
    (timedelta(hours=2), "appointment_reminder_2h"),
)


def schedule_reminders(
    booking: Booking, config: BusinessConfig, now: datetime
) -> list[Reminder]:
    """24h and 2h reminders for a confirmed booking.

    Reminders whose send time is already past are dropped (booking made
    3 hours ahead gets only the 2h reminder; booking made 1 hour ahead
    gets none — the confirmation message itself is the reminder).
    """
    if booking.status is not BookingStatus.CONFIRMED:
        return []
    service = config.services.get(booking.service_id)
    service_name = service.name if service else booking.service_id
    when = booking.start.strftime("%a %d %b at %H:%M")
    reminders = []
    for offset, template in REMINDER_OFFSETS:
        send_at = booking.start - offset
        if send_at > now:
            reminders.append(
                Reminder(
                    booking_id=booking.id,
                    to_phone=booking.customer_phone,
                    send_at=send_at,
                    template_name=template,
                    parameters=(booking.customer_name, service_name, when, config.name),
                )
            )
    return reminders


def no_show_risk(
    booking: Booking,
    now: datetime,
    prior_completed: int = 0,
    prior_no_shows: int = 0,
) -> dict:
    """Explainable no-show risk score (0-100) with named factors.

    This is a transparent heuristic for prioritising reminder effort —
    e.g. an extra confirmation nudge for high-risk bookings — not a
    trained model, and it is never used to refuse a booking.
    """
    score = 10
    factors: list[str] = ["base rate (+10)"]

    lead_days = (booking.start - now).days
    if lead_days >= 7:
        score += 20
        factors.append(f"booked {lead_days} days ahead — easy to forget (+20)")
    elif lead_days >= 3:
        score += 10
        factors.append(f"booked {lead_days} days ahead (+10)")

    if prior_completed == 0 and prior_no_shows == 0:
        score += 15
        factors.append("first-time customer, no visit history (+15)")
    if prior_no_shows:
        bump = min(prior_no_shows * 20, 40)
        score += bump
        factors.append(f"{prior_no_shows} previous no-show(s) (+{bump})")
    if prior_completed >= 3:
        score -= 10
        factors.append(f"loyal customer, {prior_completed} completed visits (-10)")

    if booking.start.weekday() >= 5:
        score += 10
        factors.append("weekend appointment (+10)")
    if booking.start.hour < 9:
        score += 10
        factors.append("early-morning appointment (+10)")

    score = max(0, min(100, score))
    level = "high" if score >= 55 else "medium" if score >= 35 else "low"
    return {"score": score, "level": level, "factors": factors}
