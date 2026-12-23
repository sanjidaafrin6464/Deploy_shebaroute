"""Faithful Bangla <-> English translation of symptom descriptions with an LLM.

The small M2M100 model mistranslates many symptom words (in testing it turned "urine"
into নদী, "river", and "chest" into চোখ, "eye"). A large LLM (the same OpenAI-compatible
endpoint as the care guide, e.g. Groq gpt-oss-120b) translates far better. It is asked to
translate only: keep every symptom, body part, number, duration and negation, and add
nothing. Output that fails simple checks (wrong script, empty, far too long or short) is
rejected, and the caller falls back to M2M100, so translation never stops working.

Privacy: when switched on, the text being translated is sent to the LLM provider.
"""
from __future__ import annotations

import json
import logging
import re

logger = logging.getLogger(__name__)

BENGALI = re.compile(r"[\u0980-\u09FF]")
RULES = (
    "You translate patients' symptom descriptions for a Bangladeshi health app.\n"
    "Translate faithfully and completely. Keep every symptom, body part, number, duration, frequency, "
    "severity word and negation (no / not / না / নেই) exactly as meant. Do not add, explain, diagnose "
    "or summarise anything, and never add a symptom the patient did not mention.\n"
    "Bangla input may contain spelling mistakes, especially when it comes from speech recognition, which "
    "writes words as they sound (for example বোমি for বমি 'vomiting/nausea', চালা পোরা or জালা পোড়া for "
    "জ্বালাপোড়া 'burning', কোছে or কোরছে for করছে, মাতা for মাথা). Read each such word as the everyday "
    "symptom word it most likely is. If a word still makes no sense as a symptom, keep it as it sounds "
    "instead of guessing a meaning.\n"
    "Use plain, everyday words a patient would use."
)
TEXT_FORMAT = 'Reply with JSON only: {"translation": "..."}'

SPEECH_FORMAT = ('Reply with JSON only: {"corrected_bangla": "the same Bangla with only the misheard or misspelt '
                 'words fixed, nothing added or removed", "translation": "the English translation"}')


class TranslationError(Exception):
    pass


class LLMTranslator:
    def __init__(self, url: str = "", key: str = "", model: str = "", timeout: float = 20.0):
        self.url, self.key, self.model, self.timeout = url, key, model or "openai/gpt-oss-120b", timeout

    @property
    def configured(self):
        return bool(self.url and self.key)

    def health(self):
        return {"status": "ready" if self.configured else "not_configured", "model": self.model if self.configured else None}

    def _call(self, instruction: str, text: str, keys=("translation",)):
        import httpx
        try:
            reply = httpx.post(self.url, timeout=self.timeout, headers={"Authorization": f"Bearer {self.key}"}, json={
                "model": self.model, "temperature": 0, "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": RULES}, {"role": "user", "content": f"{instruction}\n\n{text}"}]})
        except httpx.HTTPError as error:
            raise TranslationError(f"network: {type(error).__name__}") from error
        if reply.status_code != 200:
            raise TranslationError(f"status {reply.status_code}")
        try:
            content = reply.json()["choices"][0]["message"]["content"]
            data = json.loads(content[content.find("{"):content.rfind("}") + 1])
            out = [" ".join(str(data[key]).split()) for key in keys]
        except (KeyError, IndexError, ValueError, TypeError) as error:
            raise TranslationError("bad response") from error
        return out[0] if len(out) == 1 else out

    @staticmethod
    def _check(source: str, out: str, want_bangla: bool) -> str:
        if not out:
            raise TranslationError("empty")
        bangla_share = len(BENGALI.findall(out)) / max(1, sum(c.isalpha() for c in out))
        if want_bangla and bangla_share < 0.6:
            raise TranslationError("not Bangla")
        if not want_bangla and bangla_share > 0.05:
            raise TranslationError("not English")
        # A faithful translation is roughly as long as its source; wildly different = added or dropped content.
        ratio = len(out) / max(1, len(source))
        if not 0.3 <= ratio <= 3.5:
            raise TranslationError(f"length ratio {ratio:.2f}")
        return out

    def to_english(self, bangla: str) -> str:
        return self._check(bangla, self._call(TEXT_FORMAT + "\n\nTranslate this Bangla symptom description into English:", bangla), False)

    def speech_to_english(self, heard: str, context: str = "") -> tuple[str, str]:
        """For Bangla written down by speech recognition: fix misheard words, then translate.
        Returns (corrected Bangla to show the patient, English)."""
        corrected, english = self._call("This Bangla was written down by speech recognition and may contain misheard "
                                        "words. " + (context + " " if context else "") + SPEECH_FORMAT + "\n\nBangla:", heard,
                                        keys=("corrected_bangla", "translation"))
        # The fix must stay close to what was heard: same script, similar length.
        corrected = self._check(heard, corrected, True)
        if not 0.6 <= len(corrected) / max(1, len(heard)) <= 1.6:
            raise TranslationError("correction changed too much")
        return corrected, self._check(corrected, english, False)

    def to_bangla(self, english: str) -> str:
        return self._check(english, self._call(TEXT_FORMAT + "\n\nTranslate this English symptom description into natural Bangla:", english), True)
