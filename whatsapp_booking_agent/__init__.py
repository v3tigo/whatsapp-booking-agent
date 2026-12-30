"""WhatsApp-first appointment booking automation (working prototype).

Public API: BookingAgent, BusinessConfig, parse_webhook, and the
outbound payload builders. Standard library only.
"""

from .availability import AvailabilityEngine
from .conversation import BookingAgent, State
from .models import (
    Booking,
    BookingStatus,
    BusinessConfig,
    InboundMessage,
    Service,
    sample_config,
)
from .reminders import no_show_risk, schedule_reminders
from .whatsapp import (
    build_template_message,
    build_text_message,
    parse_webhook,
    verify_webhook,
)

__version__ = "0.1.0"

__all__ = [
    "AvailabilityEngine", "Booking", "BookingAgent", "BookingStatus",
    "BusinessConfig", "InboundMessage", "Service", "State",
    "build_template_message", "build_text_message", "no_show_risk",
    "parse_webhook", "sample_config", "schedule_reminders",
    "verify_webhook",
]
