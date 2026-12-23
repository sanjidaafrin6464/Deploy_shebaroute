"""Optional cloud speech recognition (Groq Whisper Large v3) for Bangla voice.

Flow when it is switched on: Bangla audio -> Whisper Large v3 writes down the *Bangla*
words (transcription, language "bn") -> the app's own M2M100 translator turns them into
English. The patient sees the Bangla words they said, which they can check, and the
English goes through the normal review step before any prediction.

If the cloud call fails, is rate-limited or is not configured, the caller falls back to
the app's own Whisper (on the Hugging Face Space or locally), so voice never breaks.
Privacy: when switched on, the voice recording is sent to the speech provider.
"""
from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# Groq's transcription endpoint accepts these containers (see its speech-to-text docs).
SUPPORTED = {".flac", ".mp3", ".mp4", ".mpeg", ".mpga", ".m4a", ".ogg", ".wav", ".webm"}
# A short Bangla vocabulary hint: Whisper's prompt steers spelling toward these words.
# Kept short because the prompt is limited to 224 tokens and Bangla uses many tokens per word.
VOCABULARY_HINT = "মাথাব্যথা করছে, জ্বর, কাশি, বুকে ব্যথা, শ্বাসকষ্ট, বমি বমি ভাব, প্রস্রাবে জ্বালাপোড়া।"  # 167 tokens
# For the booking assistant: Dhaka area names (বনানী was heard as "বনা নিতে" without it).
# 201 Whisper tokens; the remaining demo areas are fixed by the LLM clean-up step.
BOOKING_HINT = "বনানী, গুলশান, ধানমন্ডি, উত্তরা, মিরপুর, মোহাম্মদপুর, বাড্ডা, বসুন্ধরা, খিলগাঁও, ওয়ারী, লালমাটিয়া, বনশ্রী।"


class CloudSpeechError(Exception):
    pass


class CloudSpeech:
    def __init__(self, url: str = "", key: str = "", model: str = "", timeout: float = 30.0):
        self.url, self.key, self.model, self.timeout = url, key, model or "whisper-large-v3", timeout

    @property
    def configured(self):
        return bool(self.url and self.key)

    def health(self):
        return {"status": "ready" if self.configured else "not_configured", "model": self.model if self.configured else None}

    def accepts(self, path: str) -> bool:
        return self.configured and Path(path).suffix.lower() in SUPPORTED

    def transcribe_bangla(self, path: str, hint: str = VOCABULARY_HINT) -> str:
        """Bangla text of the recording. Raises CloudSpeechError on any problem."""
        import httpx
        try:
            with open(path, "rb") as audio:
                reply = httpx.post(self.url, timeout=self.timeout, headers={"Authorization": f"Bearer {self.key}"},
                                   files={"file": (Path(path).name, audio)},
                                   data={"model": self.model, "language": "bn", "prompt": hint,
                                         "response_format": "json", "temperature": "0"})
        except httpx.HTTPError as error:
            raise CloudSpeechError(f"network: {type(error).__name__}") from error
        if reply.status_code != 200:
            raise CloudSpeechError(f"status {reply.status_code}")
        try:
            text = " ".join(str(reply.json().get("text", "")).split())
        except ValueError as error:
            raise CloudSpeechError("bad response") from error
        # Whisper sometimes echoes the vocabulary hint on silence; treat that as nothing heard.
        if len(text) < 3 or text == hint or text in hint:
            raise CloudSpeechError("empty transcript")
        return text
