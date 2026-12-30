"""Availability engine: which start times can actually be booked?

Rules enforced, in order:
- the date is not in the past and not beyond ``max_advance_days``;
- the business is open that weekday;
- the whole service fits inside opening hours and outside breaks;
- the start is at least ``min_notice_hours`` from ``now``;
- no clash with an existing confirmed booking, including the buffer
  gap required between appointments (double-booking prevention).
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .models import Booking, BookingStatus, BusinessConfig


class AvailabilityEngine:
    def __init__(self, config: BusinessConfig) -> None:
        self.config = config
        self.tz = ZoneInfo(config.timezone)

    def localise(self, day: date, at: time) -> datetime:
        return datetime.combine(day, at, tzinfo=self.tz)

    def slots_for_date(
        self,
        service_id: str,
        day: date,
        existing_bookings: list[Booking],
        now: datetime,
    ) -> list[datetime]:
        """All bookable start times for ``service_id`` on ``day``."""
        service = self.config.service(service_id)
        now_local = now.astimezone(self.tz)

        if day < now_local.date():
            return []
        if day > now_local.date() + timedelta(days=self.config.max_advance_days):
            return []

        window = self.config.business_hours.get(day.weekday())
        if window is None:
            return []

        duration = timedelta(minutes=service.duration_minutes)
        step = timedelta(minutes=self.config.slot_step_minutes)
        earliest = now_local + timedelta(hours=self.config.min_notice_hours)
        day_breaks = self.config.breaks.get(day.weekday(), [])

        slots: list[datetime] = []
        cursor = self.localise(day, window.start)
        close = self.localise(day, window.end)
        while cursor + duration <= close:
            end = cursor + duration
            if cursor >= earliest and not self._hits_break(cursor, end, day_breaks, day) \
                    and not self._clashes(cursor, end, existing_bookings):
                slots.append(cursor)
            cursor += step
        return slots

    def is_slot_available(
        self,
        service_id: str,
        start: datetime,
        existing_bookings: list[Booking],
        now: datetime,
    ) -> bool:
        """Re-check one slot (used at confirm time to prevent races)."""
        start_local = start.astimezone(self.tz)
        return start_local in self.slots_for_date(
            service_id, start_local.date(), existing_bookings, now
        )

    def next_available_date(
        self,
        service_id: str,
        existing_bookings: list[Booking],
        now: datetime,
        from_day: date | None = None,
    ) -> date | None:
        """First date within the booking window that has any slot."""
        start = from_day or now.astimezone(self.tz).date()
        for offset in range(self.config.max_advance_days + 1):
            day = start + timedelta(days=offset)
            if self.slots_for_date(service_id, day, existing_bookings, now):
                return day
        return None

    # -- internals ---------------------------------------------------------

    def _hits_break(self, start: datetime, end: datetime, breaks, day: date) -> bool:
        for brk in breaks:
            break_start = self.localise(day, brk.start)
            break_end = self.localise(day, brk.end)
            if start < break_end and break_start < end:
                return True
        return False

    def _clashes(
        self, start: datetime, end: datetime, existing_bookings: list[Booking]
    ) -> bool:
        """True if [start, end) is too close to a confirmed booking.

        The buffer is applied on both sides of the existing booking, so
        a new appointment must finish ``buffer_minutes`` before the next
        one starts and start ``buffer_minutes`` after the previous ends.
        Cancelled/completed/no-show bookings never block a slot.
        """
        buffer = timedelta(minutes=self.config.buffer_minutes)
        for booking in existing_bookings:
            if booking.status is not BookingStatus.CONFIRMED:
                continue
            if start < booking.end + buffer and booking.start - buffer < end:
                return True
        return False
