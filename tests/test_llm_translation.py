import io
import unittest
import unittest.mock
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.services.cloud_speech import CloudSpeech
from backend.app.services.llm_translation import LLMTranslator, TranslationError

CHAT = "https://api.groq.com/openai/v1/chat/completions"


def llm_reply(text, status=200):
    return httpx.Response(status, json={"choices": [{"message": {"content": '{"translation": "%s"}' % text}}]})


class TranslatorTests(unittest.TestCase):
    def setUp(self):
        self.t = LLMTranslator(CHAT, "key")

    def test_both_directions(self):
        with unittest.mock.patch("httpx.post", return_value=llm_reply("I pass urine very often and my chest hurts.")) as post:
            self.assertEqual(self.t.to_english("আমার ঘন ঘন প্রস্রাব হয় এবং বুকে ব্যথা করে।"), "I pass urine very often and my chest hurts.")
        body = post.call_args.kwargs["json"]
        self.assertEqual(body["temperature"], 0)
        self.assertIn("negation", body["messages"][0]["content"])
        with unittest.mock.patch("httpx.post", return_value=llm_reply("আমার ঘন ঘন প্রস্রাব হয় এবং বুকে ব্যথা করে।")):
            self.assertIn("প্রস্রাব", self.t.to_bangla("I pass urine very often and my chest hurts."))

    def test_wrong_script_empty_or_odd_length_is_rejected(self):
        cases = [(self.t.to_english, "আমার বুকে ব্যথা", llm_reply("আমার বুকে ব্যথা")),          # not English
                 (self.t.to_bangla, "My chest hurts a lot", llm_reply("My chest hurts a lot")),  # not Bangla
                 (self.t.to_english, "আমার বুকে ব্যথা করে", llm_reply("")),                       # empty
                 (self.t.to_english, "আমার বুকে ব্যথা করে", llm_reply("Pain. " * 40)),            # far too long
                 (self.t.to_english, "আমার বুকে ব্যথা করে", llm_reply("ok", status=429))]
        for fn, source, reply in cases:
            with unittest.mock.patch("httpx.post", return_value=reply):
                with self.assertRaises(TranslationError):
                    fn(source)


class EndpointTests(unittest.TestCase):
    def client(self, **extra):
        base = Settings(Path("/no-trained-model"), "cpu", "cpu", "int8", "medium", "facebook/m2m100_418M", False)
        context = TestClient(create_app(base.__class__(**{**base.__dict__, **extra})))
        self.addCleanup(context.__exit__, None, None, None)
        return context.__enter__()

    def test_translate_and_readback_use_the_llm(self):
        client = self.client(care_guide_llm_url=CHAT, care_guide_llm_key="key")
        with unittest.mock.patch.object(LLMTranslator, "to_english", return_value="My chest hurts."), \
             unittest.mock.patch.object(client.app.state.models, "run") as m2m:
            body = client.post("/api/translate", json={"bangla_text": "আমার বুকে ব্যথা করে"}).json()
        self.assertEqual(body["english_text"], "My chest hurts.")
        m2m.assert_not_called()
        with unittest.mock.patch.object(LLMTranslator, "to_bangla", return_value="আমার বুকে ব্যথা করে।"):
            self.assertEqual(client.post("/api/readback", json={"english_text": "My chest hurts."}).json()["bangla_text"], "আমার বুকে ব্যথা করে।")
        self.assertEqual(client.get("/api/health").json()["llm_translation"]["status"], "ready")

    def test_llm_failure_falls_back_to_m2m100(self):
        client = self.client(care_guide_llm_url=CHAT, care_guide_llm_key="key")
        with unittest.mock.patch.object(LLMTranslator, "to_english", side_effect=TranslationError("status 429")), \
             unittest.mock.patch.object(client.app.state.models, "run", return_value="My chest hurts.") as m2m:
            body = client.post("/api/translate", json={"bangla_text": "আমার বুকে ব্যথা করে"}).json()
        self.assertEqual(body["english_text"], "My chest hurts.")
        m2m.assert_called_once_with("text_translation", "translate", "আমার বুকে ব্যথা করে")

    def test_voice_path_uses_the_llm_after_cloud_speech(self):
        client = self.client(care_guide_llm_url=CHAT, care_guide_llm_key="key",
                             speech_api_url="https://api.groq.com/openai/v1/audio/transcriptions")
        with unittest.mock.patch.object(CloudSpeech, "transcribe_bangla", return_value="আমার প্রস্রাব অনেক বেশি হয়"), \
             unittest.mock.patch.object(LLMTranslator, "to_english", return_value="I pass a lot of urine."):
            body = client.post("/api/transcribe", files={"file": ("r.webm", io.BytesIO(b"x"), "audio/webm")}).json()
        self.assertEqual(body["english_text"], "I pass a lot of urine.")

    def test_switch_off(self):
        with unittest.mock.patch.dict("os.environ", {"TRANSLATION_LLM": "off"}):
            client = self.client(care_guide_llm_url=CHAT, care_guide_llm_key="key")
        self.assertEqual(client.get("/api/health").json()["llm_translation"]["status"], "not_configured")


if __name__ == "__main__":
    unittest.main()
