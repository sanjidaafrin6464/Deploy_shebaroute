"""One interface for text messages to the caller.

Demo mode sends nothing: messages are logged on the server with the number masked and shown in
the phone simulator. A pilot adds a class with the same `send` for a local bulk-SMS provider
and returns it from `sms_from_mode`.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


class DemoSms:
    mode = "demo"

    def send(self, phone: str, text: str, kind: str, send_at: str | None = None) -> dict:
        logger.info("DEMO SMS (%s) to %s***%s, %s", kind, phone[:3], phone[-2:], "due " + send_at if send_at else "now")
        return {"kind": kind, "text": text, "send_at": send_at, "status": "demo_not_sent"}


def sms_from_mode(mode: str):
    if mode == "demo":
        return DemoSms()
    raise ValueError("SMS_MODE must be demo: no SMS provider is connected yet (backend/app/services/sms.py).")
