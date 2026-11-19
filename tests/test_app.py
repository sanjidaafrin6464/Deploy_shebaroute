import tempfile
import unittest
import unittest.mock
from pathlib import Path
from fastapi.testclient import TestClient
from backend.app.main import create_app
from backend.app.config import Settings
from backend.app.errors import ServiceError
from backend.app.inspect_model import inspect_model
from backend.app.text import clean_text


class AppTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings(Path("/no-trained-model"), "cpu", "cpu", "int8", "medium", "Helsinki-NLP/opus-mt-bn-en", False)
        self.app = create_app(self.settings)
        self.client_context = TestClient(self.app)
        self.client = self.client_context.__enter__()

    def tearDown(self):
        self.client_context.__exit__(None, None, None)

    def test_page_and_actual_unavailability(self):
        self.assertIn("Which doctor should you see?", self.client.get("/").text)
        status = self.client.get("/api/health").json()
        self.assertFalse(status["ready"])
        self.assertEqual(set(status["models"]), {"classifier", "speech", "text_translation"})
        reply = self.client.post("/api/predict", json={"english_symptoms": "I have had an itchy rash on my arms for two weeks."})
        self.assertEqual(reply.status_code, 503)
        self.assertNotIn("predictions", reply.json())

    def test_readback_validation_and_unavailability(self):
        self.assertEqual(self.client.post("/api/readback", json={"english_text": "My chest hurts."}).status_code, 503)
        self.assertEqual(self.client.post("/api/readback", json={"english_text": "আমার বুকে ব্যথা"}).status_code, 422)
        self.assertEqual(self.client.post("/api/readback", json={"english_text": "My chest hurts.", "extra": 1}).status_code, 422)

    def test_readback_uses_translator(self):
        calls = []
        def run(name, method, *args):
            calls.append((name, method, args)); return "আমার বুকে ব্যথা করছে"
        import backend.app.services.registry as registry_module
        with unittest.mock.patch.object(registry_module.ModelRegistry, "run", lambda self, *a: run(*a)):
            reply = self.client.post("/api/readback", json={"english_text": "My chest hurts."})
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(reply.json()["bangla_text"], "আমার বুকে ব্যথা করছে")
        self.assertEqual(calls, [("text_translation", "to_bangla", ("My chest hurts.",))])

    def test_wrong_language_and_fields(self):
        self.assertEqual(self.client.post("/api/predict", json={"english_symptoms": "কয়েক দিন ধরে আমার মাথা ব্যথা করছে।"}).status_code, 422)
        self.assertEqual(self.client.post("/api/translate", json={"bangla_text": "My head hurts."}).status_code, 422)
        self.assertEqual(self.client.post("/api/predict", json={"english_symptoms": "A full sentence about symptoms.", "specialty": "injected"}).status_code, 422)
        self.assertEqual(self.client.post("/api/predict", json={"english_symptoms": ""}).status_code, 422)

    def test_text_translation_stays_separate(self):
        reply = self.client.post("/api/translate", json={"bangla_text": "আমার মাথা ব্যথা করছে।"})
        self.assertEqual(reply.status_code, 503)
        self.assertNotIn("english_text", reply.json())

    def test_audio_cleanup_after_inference_error(self):
        # An error-only spy, not a fake transcript or prediction.
        seen = []
        class RejectingAudio:
            def transcribe(self, path):
                seen.append(path)
                assert Path(path).is_file()
                raise ServiceError("Unclear audio", "unclear_audio")
        self.app.state.models.items["speech"] = RejectingAudio()
        response = self.client.post("/api/transcribe", files={"file": ("voice.wav", b"invalid-audio", "audio/wav")})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(len(seen), 1)
        self.assertFalse(Path(seen[0]).exists())
        self.assertEqual(self.client.post("/api/transcribe", files={"file": ("file.exe", b"x", "application/octet-stream")}).status_code, 415)
        self.assertEqual(self.client.post("/api/transcribe", files={"file": ("empty.wav", b"", "audio/wav")}).status_code, 422)

    def test_cleaning_and_no_fallback(self):
        self.assertEqual(clean_text("  I have\n a rash. \t"), "I have a rash.")
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "Missing exported model files"):
                inspect_model(Path(directory))


if __name__ == "__main__":
    unittest.main()


class LoadServicesTests(unittest.TestCase):
    def test_switched_off_services_are_reported_not_loaded(self):
        from dataclasses import replace
        from backend.app.config import Settings
        from backend.app.services.registry import ModelRegistry
        registry = ModelRegistry(replace(Settings.from_env(), load_models=True, load_services=()))
        registry.load()
        health = registry.health()
        self.assertEqual({m["status"] for m in health["models"].values()}, {"disabled"})
        self.assertIn("LOAD_SERVICES", health["models"]["classifier"]["message"])
