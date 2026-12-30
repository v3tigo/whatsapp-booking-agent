"""Core domain models for the WhatsApp booking agent.

Everything here is plain dataclasses from the standard library so the
project runs anywhere Python 3.11+ runs, with no pip installs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time
from enum import Enum


@dataclass(frozen=True)
class Service:
    """A bookable service, e.g. a 30-minute clinic consultation."""

    id: str
    name: str
    duration_minutes: int
    description: str = ""

    def __post_init__(self) -> None:
        if self.duration_minutes <= 0:
            raise ValueError("duration_minutes must be positive")


@dataclass(frozen=True)
class TimeWindow:
    """An opening-hours or break window within a single day."""

    start: time
    end: time

    def __post_init__(self) -> None:
        if self.end <= self.start:
            raise ValueError("window end must be after start")


@dataclass
class BusinessConfig:
    """Configuration for one business (clinic, salon, consultant, ...).

    ``business_hours`` and ``breaks`` are keyed by weekday number
    (Monday=0 ... Sunday=6, matching ``date.weekday()``). A missing key
    or ``None`` value means the business is closed that day.
    """

    name: str
    timezone: str = "Africa/Lagos"
    services: dict[str, Service] = field(default_factory=dict)
    business_hours: dict[int, TimeWindow | None] = field(default_factory=dict)
    breaks: dict[int, list[TimeWindow]] = field(default_factory=dict)
    buffer_minutes: int = 10
    min_notice_hours: float = 2.0
    max_advance_days: int = 30
    slot_step_minutes: int = 30

    def service(self, service_id: str) -> Service:
        try:
            return self.services[service_id]
        except KeyError:
            raise KeyError(f"unknown service: {service_id!r}") from None


class BookingStatus(str, Enum):
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    NO_SHOW = "no_show"


@dataclass
class Booking:
    """One appointment. ``start``/``end`` are timezone-aware datetimes."""

    id: str
    customer_phone: str
    customer_name: str
    service_id: str
    start: datetime
    end: datetime
    status: BookingStatus = BookingStatus.CONFIRMED
    created_at: datetime | None = None
    source_message_id: str | None = None

    def overlaps(self, start: datetime, end: datetime) -> bool:
        return self.start < end and start < self.end

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "customer_phone": self.customer_phone,
            "customer_name": self.customer_name,
            "service_id": self.service_id,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "status": self.status.value,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "source_message_id": self.source_message_id,
        }


@dataclass(frozen=True)
class InboundMessage:
    """A normalised inbound WhatsApp message, provider details stripped."""

    message_id: str
    from_phone: str
    text: str
    timestamp: datetime | None = None
    profile_name: str | None = None
    message_type: str = "text"
    phone_number_id: str | None = None


@dataclass(frozen=True)
class Reminder:
    """A scheduled reminder to send before an appointment."""

    booking_id: str
    to_phone: str
    send_at: datetime
    template_name: str
    parameters: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "booking_id": self.booking_id,
            "to_phone": self.to_phone,
            "send_at": self.send_at.isoformat(),
            "template_name": self.template_name,
            "parameters": list(self.parameters),
        }


def sample_config() -> BusinessConfig:
    """Illustrative sample clinic config used by the demo and tests.

    This is sample data for a fictional business, not a real client.
    """
    weekday = TimeWindow(time(9, 0), time(17, 0))
    lunch = [TimeWindow(time(13, 0), time(14, 0))]
    return BusinessConfig(
        name="Sample Clinic (demo)",
        timezone="Africa/Lagos",
        services={
            "consultation": Service(
                "consultation", "General consultation", 30,
                "In-person appointment with a clinician.",
            ),
            "follow_up": Service(
                "follow_up", "Follow-up visit", 15,
                "Short review appointment.",
            ),
            "health_check": Service(
                "health_check", "Full health check", 60,
                "Longer screening appointment.",
            ),
        },
        business_hours={
            0: weekday, 1: weekday, 2: weekday, 3: weekday, 4: weekday,
            5: TimeWindow(time(10, 0), time(14, 0)),  # Saturday
            6: None,  # Sunday closed
        },
        breaks={0: lunch, 1: lunch, 2: lunch, 3: lunch, 4: lunch},
        buffer_minutes=10,
        min_notice_hours=2,
        max_advance_days=30,
        slot_step_minutes=30,
    )
