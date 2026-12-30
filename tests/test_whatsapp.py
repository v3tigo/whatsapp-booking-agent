import json
import unittest
from pathlib import Path

from whatsapp_booking_agent.whatsapp import (
    build_template_message, build_text_message, parse_webhook,
    verify_webhook)

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def payload_with(message):
    return {"entry": [{"changes": [{"value": {
        "metadata": {"phone_number_id": "1234567890"},
        "contacts": [{"profile": {"name": "Adaeze Okafor"},
                      "wa_id": "2348000000000"}],
        "messages": [message],
    }}]}]}


class WebhookParsingTests(unittest.TestCase):
    def test_parses_sample_webhook_file(self):
        payload = json.loads((EXAMPLES / "webhook_payload.json").read_text())
        messages = parse_webhook(payload)
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0].text, "Hi, I would like to book an appointment")
        self.assertEqual(messages[0].from_phone, "2348000000000")
        self.assertEqual(messages[0].profile_name, "Adaeze Okafor")
        self.assertTrue(messages[0].message_id.startswith("wamid."))
        self.assertIsNotNone(messages[0].timestamp)

    def test_status_only_callback_is_ignored_safely(self):
        payload = {"entry": [{"changes": [{"value": {
            "metadata": {"phone_number_id": "1234567890"},
            "statuses": [{"id": "wamid.x", "status": "delivered",
                          "recipient_id": "2348000000000"}],
        }}]}]}
        self.assertEqual(parse_webhook(payload), [])

    def test_interactive_list_reply_and_button_reply(self):
        msg = {"id": "wamid.1", "from": "2348000000000", "type": "interactive",
               "timestamp": "1735689600",
               "interactive": {"type": "list_reply",
                               "list_reply": {"id": "svc1",
                                              "title": "General consultation"}}}
        self.assertEqual(parse_webhook(payload_with(msg))[0].text,
                         "General consultation")
        msg = {"id": "wamid.2", "from": "2348000000000", "type": "button",
               "timestamp": "1735689600",
               "button": {"payload": "yes", "text": "Yes"}}
        self.assertEqual(parse_webhook(payload_with(msg))[0].text, "Yes")

    def test_unsupported_and_malformed_payloads_do_not_crash(self):
        image = {"id": "wamid.3", "from": "2348000000000", "type": "image",
                 "image": {"id": "media1"}}
        self.assertEqual(parse_webhook(payload_with(image)), [])
        self.assertEqual(parse_webhook({}), [])
        self.assertEqual(parse_webhook({"entry": None}), [])
        self.assertEqual(parse_webhook("not a dict"), [])

    def test_verify_webhook_handshake(self):
        self.assertEqual(
            verify_webhook("subscribe", "secret-token", "challenge123",
                           expected_token="secret-token"),
            "challenge123")
        self.assertIsNone(
            verify_webhook("subscribe", "wrong", "challenge123",
                           expected_token="secret-token"))


class OutboundPayloadTests(unittest.TestCase):
    def test_text_message_shape(self):
        payload = build_text_message("2348000000000", "Hello!")
        self.assertEqual(payload["messaging_product"], "whatsapp")
        self.assertEqual(payload["type"], "text")
        self.assertEqual(payload["text"]["body"], "Hello!")

    def test_template_message_shape_with_parameters(self):
        payload = build_template_message(
            "2348000000000", "appointment_reminder_24h",
            ["Adaeze", "General consultation", "Mon 05 Jan at 09:00"])
        self.assertEqual(payload["type"], "template")
        self.assertEqual(payload["template"]["name"],
                         "appointment_reminder_24h")
        params = payload["template"]["components"][0]["parameters"]
        self.assertEqual([p["text"] for p in params],
                         ["Adaeze", "General consultation",
                          "Mon 05 Jan at 09:00"])


if __name__ == "__main__":
    unittest.main()
