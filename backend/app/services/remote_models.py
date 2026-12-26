"""Thin Vercel adapter; inference runs on the Hugging Face Space."""

import logging
import re
import threading
import time

from ..errors import ServiceError
from .numpy_classifier import InAppClassifier


logger = logging.getLogger(__name__)
NAMES = ("classifier", "speech", "text_translation")
# After the Space fails to classify, use the in-app model straight away for this long.
SPACE_REST_SECONDS = 300
PREDICT_SECONDS = 25


class RemoteModels:
    def __init__(self, settings):
        self.settings = settings
        self.client = None
        self.in_app = InAppClassifier(settings.in_app_model_repo)
        self.space_rests_until = 0
        self.lock = threading.Lock()
        self.last_health = 0
        self.cached = self._unavailable(
            "Connecting to the Hugging Face model service.",
            "loading",
        )

    @staticmethod
    def _unavailable(message, status="error"):
        return {
            "status": "loading" if status == "loading" else "degraded",
            "ready": False,
            "models": {
                name: {
                    "status": status,
                    "message": message,
                }
                for name in NAMES
            },
            "classifier_tag": "speciality_biomedbert",
            "max_tokens": 256,
            "inference_device": "Hugging Face Space",
            "id2label": {},
        }

    def _connect(self):
        if self.client is None:
            with self.lock:
                if self.client is None:
                    from gradio_client import Client

                    self.client = Client(
                        self.settings.hf_space_id,
                        token=self.settings.hf_api_token or None,
                        verbose=False,
                        httpx_kwargs={"timeout": 20.0},
                    )

        return self.client

    @staticmethod
    def unwrap(result):
        if not isinstance(result, dict):
            raise ServiceError(
                "The Hugging Face service returned an invalid response.",
                "remote_response",
                502,
            )

        if "error" in result:
            detail = result["error"]

            raise ServiceError(
                detail.get("message", "Model request failed."),
                detail.get("code", "inference_failed"),
                int(result.get("status_code", 503)),
            )

        return result

    def call(self, api_name, *args, timeout=245):
        try:
            job = self._connect().submit(
                *args,
                api_name=api_name,
            )

            return self.unwrap(job.result(timeout=timeout))

        except ServiceError:
            raise

        except TimeoutError:
            raise ServiceError(
                "The model service is taking too long. "
                "Try a shorter description or recording.",
                "model_timeout",
                504,
            ) from None

        except Exception as exc:
            if "quota" in str(exc).lower():
                raise ServiceError(
                    "Hugging Face GPU quota is exhausted. "
                    "Try again after its quota resets.",
                    "gpu_quota",
                    429,
                ) from None

            raise ServiceError(
                "The Hugging Face Space could not be reached. "
                "Open it to check its status, then retry.",
                "model_service_unavailable",
                503,
            ) from None

    def load(self):
        self.health(force=True)

    def health(self, force=False):
        now = time.monotonic()

        if force or now - self.last_health > 15:
            try:
                result = self.call("/health", timeout=4)

                if set(result.get("models", {})) != set(NAMES):
                    raise ValueError("Wrong model service contract")

                self.cached = result

            except Exception:
                self.cached = self._unavailable(
                    "The HF Space is starting or unavailable. "
                    "Open its App/Logs and retry."
                )

            self.last_health = time.monotonic()

        result = {
            **self.cached,
            "models": {
                key: dict(value)
                for key, value in self.cached["models"].items()
            },
        }

        if result["models"]["classifier"]["status"] != "ready" and self.in_app.url:
            if self.in_app.model is not None:
                result["models"]["classifier"] = {"status": "ready", "message": "Ready (running inside the app)."}
            elif not self.in_app.lock.locked():
                threading.Thread(target=self._warm_up, daemon=True).start()

        return result

    def _warm_up(self):
        try:
            self.in_app.load()
        except ServiceError:
            pass  # already logged; tried again on the next request

    def labels(self):
        mapping = self.health().get("id2label", {})

        if not mapping and self.in_app.url:
            mapping = {str(k): v for k, v in self.in_app.load().labels.items()}

        if not mapping:
            raise ServiceError(
                "Wait for the trained classifier to load "
                "before browsing model-matched doctors.",
                "model_labels_unavailable",
                503,
            )

        return mapping

    def get(self, name):
        state = self.health()["models"][name]

        if state["status"] != "ready":
            raise ServiceError(
                state["message"],
                "service_unavailable",
                503,
            )

        return self

    def _classify(self, text):
        """The Space first; the same model inside the app when the Space cannot answer."""
        error = None

        if time.monotonic() >= self.space_rests_until:
            try:
                self.get("classifier")
                return self.call("/predict", text, timeout=PREDICT_SECONDS)
            except ServiceError as problem:
                if problem.status == 422:  # the text itself was refused
                    raise
                error = problem

        if not self.in_app.url:
            raise error

        try:
            result = self.in_app.predict(text)
        except ServiceError as problem:
            raise (problem if problem.status == 422 else error or problem) from None

        if error:
            logger.warning("Space could not classify (%s); used the in-app model.", error.code)
            self.space_rests_until = time.monotonic() + SPACE_REST_SECONDS

        return result

    def run(self, name, method, *args):
        if (name, method) == ("classifier", "predict"):
            return self._classify(*args)

        self.get(name)

        endpoint, field = {
            ("text_translation", "translate"): (
                "/translate",
                "english_text",
            ),
            ("text_translation", "to_bangla"): (
                "/readback",
                "bangla_text",
            ),
        }[(name, method)]

        result = self.call(endpoint, *args)

        if not isinstance(result.get(field), str) or not result[field].strip():
            raise ServiceError(
                "The translation response was empty.",
                "remote_response",
                502,
            )

        return result[field]

    def start_speech_job(self, path):
        from gradio_client import handle_file

        self.get("speech")

        result = self.call(
            "/start_transcribe",
            handle_file(path),
            timeout=30,
        )

        if not re.fullmatch(
            r"[0-9a-f]{48}",
            str(result.get("job_id", "")),
        ):
            raise ServiceError(
                "The recording service did not return a valid job handle.",
                "remote_response",
                502,
            )

        return result

    def speech_job(self, job_id):
        if not re.fullmatch(r"[0-9a-f]{48}", job_id):
            raise ServiceError(
                "Invalid recording job.",
                "invalid_job",
                422,
            )

        response = self.call(
            "/job_status",
            job_id,
            timeout=15,
        )

        if response.get("status") in ("completed", "failed"):
            return self.unwrap(response["result"])

        return response

    def transcribe_both(self, path, wait_seconds=90):
        """Call agent: wait for the Bangla and English of one recording.

        A Space deployed before this endpoint existed only returns English; that still works,
        with "bangla" empty."""
        from gradio_client import handle_file

        self.get("speech")
        status = "/call_job_status"

        try:
            job = self.call("/start_call_transcribe", handle_file(path), timeout=30)
        except ServiceError as error:
            if error.code != "model_service_unavailable":
                raise
            job, status = self.start_speech_job(path), "/job_status"

        job_id = str(job.get("job_id", ""))
        deadline = time.monotonic() + wait_seconds

        while time.monotonic() < deadline:
            reply = self.call(status, job_id, timeout=15)

            if reply.get("status") in ("completed", "failed"):
                result = self.unwrap(reply["result"])
                return {
                    "english": str(result.get("english_text", "")),
                    "bangla": str(result.get("bangla_text") or ""),
                }

            time.sleep(1)

        raise ServiceError(
            "The model service is taking too long.",
            "model_timeout",
            504,
        )
