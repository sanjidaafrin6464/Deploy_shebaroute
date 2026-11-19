import os
import tempfile
import unittest
import sys
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend.app.config import ROOT, Settings
from backend.app.main import create_app
from backend.app.errors import ServiceError
from backend.app.services.translation import MODEL_ID, split_bangla_sentences
from backend.app.translation_review import review_hints


class CPUWorkflowTests(unittest.TestCase):
    def test_uncertain_audio_clause_is_rejected_instead_of_silently_removed(self):
        from backend.app.services.speech import BanglaSpeechTranslator
        # Confidence-boundary fixture only; not a recognition-quality benchmark.
        class WhisperFixture:
            def __init__(self, *args, **kwargs):
                self.options = kwargs
            def transcribe(self, *args, **kwargs):
                return iter([
                    SimpleNamespace(text="আমার কাশি আছে।", no_speech_prob=.05, avg_logprob=-.2),
                    SimpleNamespace(text="জ্বর নেই।", no_speech_prob=.8, avg_logprob=-1.5),
                ]), None
        with patch.dict(sys.modules, {"faster_whisper": SimpleNamespace(WhisperModel=WhisperFixture)}):
            service = BanglaSpeechTranslator("medium", "cpu", "int8", 60)
            with patch("backend.app.services.speech.decode_bounded_audio", return_value="decoded fixture"):
                with self.assertRaises(ServiceError) as caught:
                    service.transcribe("fixture.webm")
                self.assertEqual(caught.exception.code, "unclear_audio")
                self.assertIn("no partial translation", caught.exception.message)

    def test_direct_voice_uses_english_translation_and_rejects_non_english(self):
        from backend.app.services.speech import BanglaSpeechTranslator
        # Decoder boundary fixtures only; this does not measure speech accuracy.
        output = ["My ear hurts."]
        seen = {}
        class WhisperFixture:
            def __init__(self, name, **kwargs):
                seen["model"] = name
                seen["load"] = kwargs
            def transcribe(self, audio, **kwargs):
                seen["decode"] = kwargs
                return iter([SimpleNamespace(text=output[0], no_speech_prob=.05, avg_logprob=-.2)]), None
        with patch.dict(sys.modules, {"faster_whisper": SimpleNamespace(WhisperModel=WhisperFixture)}):
            service = BanglaSpeechTranslator("medium", "cpu", "int8", 60)
            with patch("backend.app.services.speech.decode_bounded_audio", return_value="decoded fixture"):
                self.assertEqual(service.transcribe("fixture.webm"), "My ear hurts.")
                self.assertEqual(seen["decode"]["task"], "translate")
                self.assertEqual(seen["decode"]["language"], "bn")
                self.assertEqual(seen["load"]["device"], "cpu")
                self.assertEqual(seen["load"]["compute_type"], "int8")
                output[0] = "আমার কানে ব্যথা।"
                with self.assertRaises(ServiceError) as caught:
                    service.transcribe("fixture.webm")
                self.assertEqual(caught.exception.code, "english_required")
            for checkpoint in ("medium.en", "turbo", "distil-large-v3"):
                with self.assertRaises(ValueError):
                    BanglaSpeechTranslator(checkpoint, "cpu", "int8", 60)

    def test_cpu_settings_override_legacy_gpu_values(self):
        with patch.dict(os.environ, {"MODEL_DEVICE": "cuda", "WHISPER_DEVICE": "cuda", "WHISPER_COMPUTE_TYPE": "float16"}):
            settings = Settings.from_env()
            self.assertEqual(settings.model_device, "cpu")
            self.assertEqual(settings.whisper_device, "cpu")
            self.assertEqual(settings.whisper_compute_type, "int8")
            self.assertEqual(settings.max_audio_seconds, 60)

    def test_sentence_processing_preserves_numbers_and_negative_wording(self):
        text = "  আমার জ্বর নেই। ৩ দিন ধরে মাথা ব্যথা। Dose 2.5 mg. No rash! "
        sentences = split_bangla_sentences(text)
        self.assertEqual(sentences, ["আমার জ্বর নেই।", "৩ দিন ধরে মাথা ব্যথা।", "Dose 2.5 mg.", "No rash!"])
        self.assertIn("2.5", " ".join(sentences))
        hints = review_hints("জ্বর নেই। ৩ দিন ধরে ব্যথা।", "I have pain for three days and no fever.")
        self.assertTrue(any("negative" in h for h in hints))
        self.assertTrue(any("digits" in h for h in hints))
        self.assertFalse(any("negative" in h for h in review_hints("আমার নাক বন্ধ।", "My nose is blocked.")))

    def test_page_split_and_absence_of_audio_upload_controls(self):
        from dataclasses import replace
        with tempfile.TemporaryDirectory() as temp:
            settings = replace(Settings.from_env(), load_models=False, data_dir=Path(temp))
            with TestClient(create_app(settings)) as client:
                landing = client.get("/")
                form = client.get("/symptoms")
                self.assertEqual(form.status_code, 200)
                self.assertIn('href="/symptoms"', landing.text)
                self.assertNotIn('id="english-input"', landing.text)
                self.assertIn('id="english-input"', form.text)
                self.assertNotIn('id="bangla-transcript"', form.text)
                self.assertIn('Translate my recording', form.text)
                self.assertNotIn('type="file"', form.text)
                self.assertNotIn('id="audio-file"', form.text)
                self.assertNotIn('id="audio-preview"', form.text)

    def test_voice_returns_english_without_text_translation_or_classification(self):
        # Explicit API contract fixture, not a real speech-translation or quality test.
        # No test or production path supplies fabricated specialty predictions.
        from dataclasses import replace
        seen = []
        class SpeechContractFixture:
            def transcribe(self, path):
                seen.append(path)
                assert Path(path).exists()
                return "My ear has been hurting for three days."
        class MustNotRun:
            def translate(self, *_):
                raise AssertionError("Voice must bypass the typed-text translator.")
            def predict(self, *_):
                raise AssertionError("Raw voice must never reach the classifier.")
        with tempfile.TemporaryDirectory() as temp:
            settings = replace(Settings.from_env(), load_models=False, data_dir=Path(temp))
            app = create_app(settings)
            with TestClient(app) as client:
                app.state.models.items.update(speech=SpeechContractFixture(), text_translation=MustNotRun(), classifier=MustNotRun())
                response = client.post("/api/transcribe", files={"file": ("recording.webm", b"speech contract fixture", "audio/webm")})
                self.assertEqual(response.status_code, 200)
                data = response.json()
                self.assertIn("english_text", data)
                self.assertNotIn("bangla_text", data)
                self.assertNotIn("predictions", data)
                self.assertEqual(data["target_language"], "en")
                self.assertTrue(data["requires_review"])
                self.assertFalse(Path(seen[0]).exists())
                registry = app.state.models
                registry.inference_lock.acquire()
                try:
                    with self.assertRaises(ServiceError) as caught:
                        registry.run("speech", "transcribe", "unused")
                    self.assertEqual(caught.exception.status, 429)
                finally:
                    registry.inference_lock.release()


if __name__ == "__main__":
    unittest.main()
