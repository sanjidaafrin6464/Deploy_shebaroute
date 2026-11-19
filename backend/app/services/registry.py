import logging
import threading
from ..config import Settings
from ..errors import ServiceError

logger = logging.getLogger(__name__)


class ModelRegistry:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.items = {}
        self.states = {name: {"status": "loading", "message": "Starting model service."} for name in ("classifier", "speech", "text_translation")}
        self.lock = threading.Lock()
        self.inference_lock = threading.Lock()

    def load(self):
        if not self.settings.load_models:
            for name in self.states:
                self.states[name] = {"status": "disabled", "message": "Model loading is disabled for development checks. No predictions are available."}
            return
        if not any(name in self.settings.load_services for name in self.states):
            for name in self.states:
                self.states[name] = {"status": "disabled", "message": "This service is switched off on this server (LOAD_SERVICES)."}
            return
        # Three independent services, initialized only at backend startup.
        from .classifier import SpecialtyClassifier
        from .translation import BanglaTranslator
        from .speech import BanglaSpeechTranslator
        s = self.settings
        try:
            import torch
            torch.set_num_threads(s.cpu_threads)
        except Exception:
            logger.exception("CPU runtime setup failed")
            for name in self.states:
                self.states[name] = {"status": "error", "message": "CPU runtime setup failed. Run setup_windows.bat or install the requirements in your Python environment; see CPU_SETUP.md."}
            return
        factories = {
            "classifier": lambda: SpecialtyClassifier(s.model_dir, "cpu"),
            "text_translation": lambda: BanglaTranslator(s.text_translation_model, "cpu"),
            "speech": lambda: BanglaSpeechTranslator(s.whisper_model, "cpu", "int8", s.max_audio_seconds, s.cpu_threads),
        }
        for name, factory in factories.items():
            if name not in s.load_services:
                with self.lock:
                    self.states[name] = {"status": "disabled", "message": "This service is switched off on this server (LOAD_SERVICES)."}
                continue
            try:
                instance = factory()
                with self.lock:
                    self.items[name] = instance
                    self.states[name] = {"status": "ready", "message": "Ready."}
            except Exception:
                logger.exception("Model service failed to load: %s", name)
                message = {"classifier": "The trained export is missing or invalid. Install it and restart.",
                           "text_translation": "M2M100 could not load. Check internet access, available RAM and the server log. Run setup_windows.bat and set TEXT_TRANSLATION_MODEL=facebook/m2m100_418M. No Docker, WSL or model-access approval is required; see CPU_SETUP.md.",
                           "speech": "CPU Whisper could not load. Check the server log, available RAM and model downloads, then restart."}[name]
                with self.lock:
                    self.states[name] = {"status": "error", "message": message}

    def get(self, name):
        with self.lock:
            item = self.items.get(name)
            state = dict(self.states[name])
        if item is None:
            raise ServiceError(state["message"], "service_unavailable", 503)
        return item

    def health(self):
        with self.lock:
            states = {name: dict(state) for name, state in self.states.items()}
        ready = all(state["status"] == "ready" for state in states.values())
        return {"status": "ready" if ready else "loading" if any(s["status"] == "loading" for s in states.values()) else "degraded",
                "ready": ready, "models": states, "classifier_tag": "speciality_biomedbert", "max_tokens": 256,
                "inference_device": "cpu", "cpu_threads": self.settings.cpu_threads,
                "text_translation_model": self.settings.text_translation_model,
                "speech_model": self.settings.whisper_model, "speech_task": "translate",
                "speech_pipeline": "Bangla audio -> Whisper direct English translation -> English review"}

    def run(self, name, method, *args):
        service = self.get(name)
        if not self.inference_lock.acquire(blocking=False):
            raise ServiceError("The CPU is processing another model request. Please wait and try again.", "busy", 429)
        try:
            return getattr(service, method)(*args)
        finally:
            self.inference_lock.release()
