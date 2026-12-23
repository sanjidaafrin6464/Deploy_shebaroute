import io
import unittest
import unittest.mock
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.errors import ServiceError
from backend.app.main import create_app
from backend.app.services.cloud_speech import VOCABULARY_HINT, CloudSpeech, CloudSpeechError

GROQ = "https://api.groq.com/openai/v1/audio/transcriptions"


def settings(**extra):
    base = Settings(Path("/no-trained-model"), "cpu", "cpu", "int8", "medium", "facebook/m2m100_418M", False)
    return base.__class__(**{**base.__dict__, **extra})


class CloudSpeechTests(unittest.TestCase):
    def setUp(self):
        self.speech = CloudSpeech(GROQ, "key")
        self.audio = Path(self.id().replace(".", "_") + ".webm")
        self.audio.write_bytes(b"fake-audio")
        self.addCleanup(self.audio.unlink, missing_ok=True)

    def test_sends_bangla_transcription_request_with_hint(self):
        reply = httpx.Response(200, json={"text": "  আমার  বুকে ব্যথা  "})
        with unittest.mock.patch("httpx.post", return_value=reply) as post:
            self.assertEqual(self.speech.transcribe_bangla(str(self.audio)), "আমার বুকে ব্যথা")
        sent = post.call_args.kwargs
        self.assertEqual(post.call_args.args[0], GROQ)
        self.assertEqual(sent["data"]["model"], "whisper-large-v3")
        self.assertEqual(sent["data"]["language"], "bn")
        self.assertEqual(sent["data"]["prompt"], VOCABULARY_HINT)
        self.assertEqual(sent["headers"]["Authorization"], "Bearer key")

    def test_failures_raise(self):
        for reply in (httpx.Response(429, json={}), httpx.Response(200, json={"text": ""}),
                      httpx.Response(200, json={"text": VOCABULARY_HINT})):
            with unittest.mock.patch("httpx.post", return_value=reply):
                with self.assertRaises(CloudSpeechError):
                    self.speech.transcribe_bangla(str(self.audio))
        with unittest.mock.patch("httpx.post", side_effect=httpx.ConnectTimeout("slow")):
            with self.assertRaises(CloudSpeechError):
                self.speech.transcribe_bangla(str(self.audio))

    def test_only_supported_formats_and_only_when_configured(self):
        self.assertTrue(self.speech.accepts("x.webm"))
        self.assertFalse(self.speech.accepts("x.opus"))
        self.assertFalse(CloudSpeech().accepts("x.webm"))


class TranscribeEndpointTests(unittest.TestCase):
    def client(self, **extra):
        context = TestClient(create_app(settings(**extra)))
        self.addCleanup(context.__exit__, None, None, None)
        return context.__enter__()

    def upload(self, client):
        return client.post("/api/transcribe", files={"file": ("rec.webm", io.BytesIO(b"fake-audio"), "audio/webm")})

    def test_cloud_bangla_then_own_translation(self):
        client = self.client(speech_api_url=GROQ, speech_api_key="key")
        registry = client.app.state.models
        with unittest.mock.patch.object(CloudSpeech, "transcribe_bangla", return_value="কাল সন্ধ্যায় বুকে ব্যথা"), \
             unittest.mock.patch.object(registry, "run", return_value="Chest pain since yesterday evening") as run:
            reply = self.upload(client)
        self.assertEqual(reply.status_code, 200)
        body = reply.json()
        self.assertEqual(body["bangla_text"], "কাল সন্ধ্যায় বুকে ব্যথা")
        self.assertEqual(body["english_text"], "Chest pain since yesterday evening")
        self.assertTrue(body["review_hints"][0].startswith("We heard (in Bangla):"))
        run.assert_called_once_with("text_translation", "translate", "কাল সন্ধ্যায় বুকে ব্যথা")

    def test_cloud_failure_falls_back_to_own_whisper(self):
        client = self.client(speech_api_url=GROQ, speech_api_key="key")
        registry = client.app.state.models
        with unittest.mock.patch.object(CloudSpeech, "transcribe_bangla", side_effect=CloudSpeechError("status 429")), \
             unittest.mock.patch.object(registry, "get", side_effect=ServiceError("Speech is loading.", "service_unavailable", 503)) as get:
            reply = self.upload(client)
        get.assert_called_with("speech")  # fell through to the app's own Whisper
        self.assertEqual(reply.status_code, 503)

    def test_key_is_reused_only_for_the_same_provider(self):
        same = self.client(speech_api_url=GROQ, care_guide_llm_url="https://api.groq.com/openai/v1/chat/completions", care_guide_llm_key="groq-key")
        self.assertEqual(same.app.state.cloud_speech.key, "groq-key")
        other = self.client(speech_api_url=GROQ, care_guide_llm_url="https://api.openai.com/v1/chat/completions", care_guide_llm_key="openai-key")
        self.assertFalse(other.app.state.cloud_speech.configured)
        self.assertEqual(self.client().get("/api/health").json()["cloud_speech"]["status"], "not_configured")


if __name__ == "__main__":
    unittest.main()


class BookingHintTests(unittest.TestCase):
    def test_booking_recording_uses_the_area_hint(self):
        import io
        from backend.app.services.cloud_speech import BOOKING_HINT
        from backend.app.services.llm_translation import LLMTranslator
        app = create_app(settings(care_guide_llm_url="https://api.groq.com/openai/v1/chat/completions",
                                  care_guide_llm_key="key", speech_api_url="https://api.groq.com/openai/v1/audio/transcriptions"))
        with unittest.mock.patch.object(CloudSpeech, "transcribe_bangla", return_value="বনানীতে রাত আটটায়") as heard, \
             unittest.mock.patch.object(LLMTranslator, "speech_to_english", return_value=("বনানীতে রাত আটটায়", "In Banani at 8 pm.")) as clean:
            body = TestClient(app).post("/api/transcribe", data={"purpose": "booking"},
                                        files={"file": ("r.webm", io.BytesIO(b"x"), "audio/webm")}).json()
        self.assertEqual(heard.call_args.args[1], BOOKING_HINT)
        self.assertIn("বনানী (Banani)", clean.call_args.args[1])
        self.assertEqual(body["bangla_text"], "বনানীতে রাত আটটায়")
