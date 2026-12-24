"""Everything the agent remembers about one call.

The state travels as a signed token between turns, so any server instance can take the next
turn (Vercel functions share no memory) and a caller cannot edit it.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid
import zlib
from dataclasses import asdict, dataclass, field

from ..errors import ServiceError

# What the agent is waiting for. The stage decides how the next input is read.
CONSENT, PROBLEM, CONFIRM, DANGER, FOLLOWUP, AREA, OFFER, URGENT, ENDED = (
    "consent", "problem", "confirm", "danger", "followup", "area", "offer", "urgent", "ended")
KEYS = {CONSENT: ["1", "2"], CONFIRM: ["1", "2"], DANGER: ["1", "2"], FOLLOWUP: ["1", "2"], OFFER: ["1", "2"], URGENT: ["9"]}
SPOKEN = (PROBLEM, AREA)
TOKEN_SECONDS = 3600
MAX_STATE_BYTES = 512 * 1024


@dataclass
class CallState:
    phone: str
    call_id: str = field(default_factory=lambda: "call-" + uuid.uuid4().hex)
    started_at: float = field(default_factory=time.time)
    stage: str = CONSENT
    consented: bool = False
    turns: int = 0                      # caller inputs after consent
    failures: int = 0                   # failed attempts in a row
    bangla: str = ""                    # the problem, as heard
    english: str = ""
    symptoms: list = field(default_factory=list)
    symptoms_confirmed: bool = False
    danger_signs: bool | None = None    # None = not asked yet
    scores: list | None = None          # [[specialty, score], ...] best first
    key_words: list = field(default_factory=list)
    followups: list = field(default_factory=list)   # [{"id", "answer"}]
    question: str = ""                  # follow-up waiting for an answer
    specialty: str = ""
    area: dict | None = None
    doctors: list | None = None         # nearest doctor ids
    offers: list | None = None          # [[doctor_id, slot], ...]
    offer: int = 0
    offer_accepted: bool = False
    booking: dict | None = None
    sms: list = field(default_factory=list)
    outcome: str = ""                   # booked, urgent, handoff, declined, hangup
    outcome_reason: str = ""
    planner: dict = field(default_factory=dict)     # how often the LLM, the rules or neither decided
    audit: list = field(default_factory=list)       # every input, tool call and decision

    def log(self, event: str, **detail):
        self.audit.append({"at": round(time.time() - self.started_at, 1), "turn": self.turns, "event": event, **detail})

    @property
    def open(self):
        return self.stage not in (URGENT, ENDED)


class TokenSigner:
    def __init__(self, secret: str):
        self.key = hashlib.sha256(b"shebaroute-call-state|" + secret.encode()).digest()

    def _sign(self, body: str) -> str:
        return hmac.new(self.key, body.encode(), hashlib.sha256).hexdigest()

    def pack(self, state: CallState) -> str:
        raw = json.dumps(asdict(state), ensure_ascii=False, separators=(",", ":")).encode()
        body = base64.urlsafe_b64encode(zlib.compress(raw)).decode()
        return f"{body}.{self._sign(body)}"

    def unpack(self, token: str) -> CallState:
        body, _, signature = token.rpartition(".")
        # Bytes: compare_digest refuses non-ASCII text.
        if not body or not hmac.compare_digest(signature.encode(), self._sign(body).encode()):
            raise ServiceError("This call isn't valid. Please call again.", "invalid_call", 400)
        try:
            unzip = zlib.decompressobj()
            raw = unzip.decompress(base64.urlsafe_b64decode(body), MAX_STATE_BYTES)
            if unzip.unconsumed_tail:
                raise ValueError("too large")
            state = CallState(**json.loads(raw))
        except (ValueError, TypeError, zlib.error):
            raise ServiceError("This call isn't valid. Please call again.", "invalid_call", 400) from None
        if time.time() - state.started_at > TOKEN_SECONDS:
            raise ServiceError("This call has ended. Please call again.", "call_expired", 410)
        return state
