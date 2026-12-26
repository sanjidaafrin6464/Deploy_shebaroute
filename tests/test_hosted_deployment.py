"""Hosting boundary/CSV concurrency tests, not ML quality tests or production fallbacks."""
import csv
import importlib.util
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend.app.config import ROOT, Settings
from backend.app.errors import ServiceError
from backend.app.main import create_app
from backend.app.services.remote_models import RemoteModels
from backend.app.services.hub_appointments import HubAppointments
from backend.app.services.appointments import FIELDS


class HostedTests(unittest.TestCase):
    def test_vercel_entry_has_no_ml_dependency(self):
        requirements = (ROOT / "requirements.txt").read_text()
        names = [line.split("=")[0].split(">")[0] for line in requirements.splitlines() if line and not line.startswith("#")]
        self.assertNotIn("torch", names)
        self.assertNotIn("transformers", names)
        with patch.dict("os.environ", {"MODEL_PROVIDER": "hf"}):
            self.assertEqual(Settings.from_env().max_upload_bytes, 4 * 1024 * 1024)

    def test_remote_errors_preserve_status_without_fabricating_predictions(self):
        remote = RemoteModels(Settings.from_env())
        remote.client = SimpleNamespace(submit=lambda *a, **k: SimpleNamespace(result=lambda **kw:
            {"error": {"code": "gpu_quota", "message": "quota exhausted"}, "status_code": 429}))
        with self.assertRaises(ServiceError) as caught:
            remote.call("/predict", "A symptom sentence.")
        self.assertEqual(caught.exception.status, 429)

    def test_hosted_voice_submission_poll_and_cleanup(self):
        # Transport fixtures only: no recognizer or specialty prediction is simulated.
        settings = replace(Settings.from_env(), model_provider="hf", load_models=False)
        app = create_app(settings)
        seen = []
        def start(self, path):
            self.get("speech")
            seen.append(path)
            if not Path(path).is_file():
                raise AssertionError("Missing temporary audio")
            return {"job_id": "a" * 48, "status": "queued"}
        with patch.object(RemoteModels, "load"), patch.object(RemoteModels, "get", return_value=None), \
             patch.object(RemoteModels, "start_speech_job", start), \
             patch.object(RemoteModels, "speech_job", return_value={"status": "running"}):
            with TestClient(app) as client:
                response = client.post("/api/transcribe", files={"file": ("voice.webm", b"transport fixture", "audio/webm")})
                self.assertEqual(response.status_code, 202)
                self.assertFalse(Path(seen[0]).exists())
                response = client.get("/api/inference-jobs/" + "a" * 48)
                self.assertEqual(response.status_code, 202)
                self.assertEqual(response.json()["status"], "running")

    def test_call_recording_waits_for_both_languages_and_works_with_an_older_space(self):
        done = {"status": "completed", "result": {"english_text": "I have a cough", "bangla_text": "কাশি"}}
        for old_space in (False, True):
            remote, calls = RemoteModels(Settings.from_env()), []
            def call(self, api, *args, **kwargs):
                calls.append(api)
                if api == "/start_call_transcribe" and old_space:
                    raise ServiceError("no such endpoint", "model_service_unavailable", 503)
                if api.startswith("/start"):
                    return {"job_id": "a" * 48, "status": "queued"}
                if old_space:
                    return {"status": "completed", "result": {"english_text": "I have a cough"}}
                return done
            with patch.object(RemoteModels, "get", return_value=None), patch.object(RemoteModels, "call", call), \
                 patch.dict("sys.modules", {"gradio_client": SimpleNamespace(handle_file=lambda p: p)}):
                heard = remote.transcribe_both("voice.wav")
            self.assertEqual(heard, {"english": "I have a cough", "bangla": "" if old_space else "কাশি"})
            self.assertEqual(calls[-1], "/job_status" if old_space else "/call_job_status")

    def test_a_call_waits_for_a_sleeping_space(self):
        from backend.app.services.remote_models import NAMES
        ready = {"status": "ready", "ready": True, "models": {n: {"status": "ready", "message": ""} for n in NAMES}, "id2label": {}}
        for awake_after, stage, reason in ((2, "confirm", ""), (999, "ended", "speech_unavailable")):
            checks = []
            def call(self, api, *args, **kwargs):
                if api == "/health":
                    checks.append(api)
                    if len(checks) <= awake_after:
                        raise ServiceError("asleep", "model_timeout", 504)
                    return ready
                if api == "/start_call_transcribe":
                    return {"job_id": "a" * 48}
                return {"status": "completed", "result": {"english_text": "My head has been aching for a long time.", "bangla_text": ""}}
            app = create_app(replace(Settings.from_env(), model_provider="hf", appointments_mode="demo", speech_api_url="", care_guide_llm_key=""))
            clock = iter(range(0, 100000, 5))
            with patch.object(RemoteModels, "call", call), patch.dict("sys.modules", {"gradio_client": SimpleNamespace(handle_file=lambda p: p)}), \
                 patch("backend.app.voice_api.time", SimpleNamespace(monotonic=lambda: next(clock), sleep=lambda s: None)):
                client = TestClient(app)
                reply = client.post("/api/voice/start", json={"phone": "01700000000"}).json()
                reply = client.post("/api/voice/turn", data={"call_token": reply["call_token"], "digit": "1"}).json()
                reply = client.post("/api/voice/turn", data={"call_token": reply["call_token"]}, files={"file": ("a.webm", b"x")}).json()
            self.assertEqual((reply["stage"], reply["outcome_reason"]), (stage, reason))
            if reason:
                self.assertEqual(reply["say"][0]["id"], "service_down")

    def test_call_records_need_a_private_dataset(self):
        from backend.app.agent.state import CallState
        from backend.app.services.call_log import HubCallLog
        state = CallState(phone="01700000000", outcome="urgent")
        with self.assertRaises(ServiceError):
            HubCallLog("", "").save(state)
        class Api:
            private, files = False, []
            def __init__(self, token=None): pass
            def repo_info(self, *a, **k): return SimpleNamespace(private=Api.private)
            def list_repo_files(self, *a, **k): return []
            def upload_file(self, **k): Api.files.append(k["path_in_repo"])
        from huggingface_hub.errors import EntryNotFoundError
        with patch("huggingface_hub.HfApi", Api), patch.object(HubCallLog, "_download", side_effect=EntryNotFoundError("none")):
            log = HubCallLog("me/private", "token")
            with self.assertRaises(ServiceError):
                log.save(state)
            Api.private = True
            log.save(CallState(phone="01700000000"))  # still running: no commit
            log.save(state)
        self.assertEqual(Api.files, [f"calls/{state.call_id}.json"])

    def test_booking_storage_fails_closed_without_credentials(self):
        store = HubAppointments(ROOT / "backend/data", None, "", "")
        with self.assertRaises(ServiceError) as caught:
            store._read()
        self.assertEqual(caught.exception.status, 503)

    def test_private_storage_and_parent_commit_conflicts(self):
        from huggingface_hub.errors import HfHubHTTPError
        from requests import Response
        class RepositoryFixture:
            sha = "snapshot-one"
            private = True
            def repo_info(self, *args, **kwargs):
                return SimpleNamespace(sha=self.sha, private=self.private)
            def create_commit(self, **kwargs):
                if kwargs["parent_commit"] != self.sha:
                    response = Response()
                    response.status_code = 412
                    raise HfHubHTTPError("parent changed", response=response)
                self.sha = "snapshot-two"
                return SimpleNamespace(oid=self.sha)
        repo = RepositoryFixture()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "appointments.csv"
            with path.open("w", newline="") as stream:
                csv.DictWriter(stream, fieldnames=FIELDS).writeheader()
            first = HubAppointments(Path(temp), None, "fixture/private", "fixture-token")
            second = HubAppointments(Path(temp), None, "fixture/private", "fixture-token")
            first.api = second.api = repo
            with patch("huggingface_hub.hf_hub_download", return_value=str(path)):
                self.assertEqual(first._read(), [])
                self.assertEqual(second._read(), [])
                first._write([])
                with self.assertRaises(ServiceError) as caught:
                    second._write([])
                self.assertEqual(caught.exception.status, 409)
                repo.private = False
                with self.assertRaises(ServiceError) as caught:
                    first._read()
                self.assertEqual(caught.exception.code, "private_storage_required")

    def test_hf_copy_preserves_current_inference_modules_and_vocabulary(self):
        for name in ["app/services/classifier.py", "app/services/translation.py", "app/services/speech.py",
                     "app/text.py", "app/safety.py", "app/explain.py", "data/english_symptom_words.txt"]:
            self.assertEqual((ROOT / "backend" / name).read_bytes(), (ROOT / "hf-space/backend" / name).read_bytes())

    def test_space_needs_no_gpu_quota_and_sends_text_label_keys(self):
        source = (ROOT / "hf-space/app.py").read_text(encoding="utf-8")
        self.assertIn('SpecialtyClassifier(Path(folder), "cpu")', source)
        self.assertNotIn("gpu_predict", source)
        self.assertIn("{str(k): v for k, v in classifier.labels.items()}", source)  # Gradio refuses number keys at startup

    def test_speech_background_job_copies_and_cleans_audio(self):
        spec = importlib.util.spec_from_file_location("space_jobs_test", ROOT / "hf-space/jobs.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        copied = []
        def rejected(path):
            copied.append(path)
            self.assertTrue(Path(path).exists())
            return {"error": {"code": "unclear_audio", "message": "Unclear fixture"}, "status_code": 422}
        jobs = module.SpeechJobs(rejected)
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "voice.webm"
            source.write_bytes(b"job transport fixture")
            handle = jobs.start(source)
            jobs.pool.shutdown(wait=True)
            self.assertEqual(jobs.status(handle["job_id"])["status"], "failed")
            self.assertTrue(copied)
            self.assertFalse(Path(copied[0]).exists())
            self.assertEqual(jobs.status("unknown")["status"], "expired")


if __name__ == "__main__":
    unittest.main()
