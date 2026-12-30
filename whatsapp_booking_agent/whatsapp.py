"""Meta WhatsApp Cloud API: webhook parsing and outbound payloads.

Inbound shape (simplified)::

    {"entry": [{"changes": [{"value": {
        "metadata": {"phone_number_id": "..."},
        "contacts": [{"profile": {"name": "..."}, "wa_id": "234..."}],
        "messages": [{"id": "wamid....", "from": "234...",
                      "timestamp": "1735689600", "type": "text",
                      "text": {"body": "Hi"}}]
    }}]}]}

Delivery/read receipts arrive in the same envelope under ``statuses``
instead of ``messages``; those are ignored safely (no reply, no crash).
"""

from __future__ import annotations

from datetime import datetime, timezone

from .models import InboundMessage


def parse_webhook(payload: dict) -> list[InboundMessage]:
    """Normalise a WhatsApp Cloud API webhook payload into messages.

    Status-only callbacks, unknown message types and malformed entries
    are skipped rather than raising: a webhook endpoint must never 500
    on a receipt, or Meta will retry and eventually disable it.
    """
    messages: list[InboundMessage] = []
    if not isinstance(payload, dict):
        return messages

    for entry in payload.get("entry", []) or []:
        for change in entry.get("changes", []) or []:
            value = change.get("value", {}) or {}
            if "messages" not in value:
                continue  # status callback (sent/delivered/read) — ignore
            phone_number_id = (value.get("metadata") or {}).get("phone_number_id")
            profiles = {
                c.get("wa_id"): (c.get("profile") or {}).get("name")
                for c in value.get("contacts", []) or []
            }
            for raw in value.get("messages", []) or []:
                text = _extract_text(raw)
                if text is None:
                    continue  # image/audio/location etc. — not handled here
                messages.append(
                    InboundMessage(
                        message_id=str(raw.get("id", "")),
                        from_phone=str(raw.get("from", "")),
                        text=text.strip(),
                        timestamp=_parse_timestamp(raw.get("timestamp")),
                        profile_name=profiles.get(raw.get("from")),
                        message_type=str(raw.get("type", "text")),
                        phone_number_id=phone_number_id,
                    )
                )
    return messages


def _extract_text(raw: dict) -> str | None:
    msg_type = raw.get("type")
    if msg_type == "text":
        return (raw.get("text") or {}).get("body", "")
    if msg_type == "button":  # template quick-reply button
        return (raw.get("button") or {}).get("text", "")
    if msg_type == "interactive":
        interactive = raw.get("interactive") or {}
        for key in ("button_reply", "list_reply"):
            reply = interactive.get(key) or {}
            if reply.get("title"):
                return reply["title"]
        return ""
    return None


def _parse_timestamp(value) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(value), tz=timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def verify_webhook(mode: str | None, token: str | None,
                   challenge: str | None, expected_token: str) -> str | None:
    """Handle Meta's GET verification handshake.

    Return the challenge string to echo back, or ``None`` to reject.
    The expected token comes from your own config/env, never the request.
    """
    if mode == "subscribe" and token == expected_token and challenge:
        return challenge
    return None


# -- outbound payload builders ---------------------------------------------
# These build the exact JSON bodies POSTed to
# https://graph.facebook.com/v21.0/{phone-number-id}/messages
# (the HTTP call itself is deliberately left to the deployment layer /
# n8n HTTP node, so this package needs no network or credentials).


def build_text_message(to_phone: str, body: str) -> dict:
    return {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to_phone,
        "type": "text",
        "text": {"preview_url": False, "body": body},
    }


def build_template_message(
    to_phone: str,
    template_name: str,
    parameters: list[str] | tuple[str, ...] = (),
    language_code: str = "en",
) -> dict:
    """Template message — required for reminders outside the 24h window."""
    components = []
    if parameters:
        components.append(
            {
                "type": "body",
                "parameters": [
                    {"type": "text", "text": str(p)} for p in parameters
                ],
            }
        )
    return {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to_phone,
        "type": "template",
        "template": {
            "name": template_name,
            "language": {"code": language_code},
            "components": components,
        },
    }
