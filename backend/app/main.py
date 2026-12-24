import asyncio
import contextlib
import logging
import os
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, File, Form, UploadFile, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from typing import Literal

from pydantic import BaseModel, ConfigDict, StrictStr, field_validator
from starlette.concurrency import run_in_threadpool

from .labels import public_label, public_prediction
from .config import ROOT, Settings
from .errors import ServiceError
from .services.registry import ModelRegistry
from .text import BENGALI, clean_text, english_script_check
from .discovery_api import install_discovery
from .translation_review import review_hints
from .voice_api import install_voice
from .care_guide import CareGuide
from .booking_agent import BookingAgent, booking_speech_context
from .services.cloud_speech import BOOKING_HINT, VOCABULARY_HINT, CloudSpeech, CloudSpeechError
from .services.llm_translation import LLMTranslator, TranslationError

logger = logging.getLogger(__name__)
ALLOWED_AUDIO = {".wav", ".mp3", ".m4a", ".webm", ".ogg", ".opus", ".flac", ".aac", ".mp4"}


class EnglishInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    english_symptoms: StrictStr

    @field_validator("english_symptoms")
    @classmethod
    def valid_text(cls, value):
        text = clean_text(value)
        if not 11 <= len(text) <= 2000:
            raise ValueError("Use an English symptom description between 11 and 2,000 characters.")
        english_script_check(text)
        return text


class ReadbackInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    english_text: StrictStr

    @field_validator("english_text")
    @classmethod
    def valid_text(cls, value):
        text = clean_text(value)
        if not 3 <= len(text) <= 2000:
            raise ValueError("Use an English description between 3 and 2,000 characters.")
        english_script_check(text)
        return text


class CareGuideInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    english_symptoms: StrictStr
    specialty: StrictStr | None = None
    urgency: Literal["urgent", "caution", ""] | None = None

    @field_validator("english_symptoms")
    @classmethod
    def valid_text(cls, value):
        text = clean_text(value)
        if not 11 <= len(text) <= 2000:
            raise ValueError("Use an English symptom description between 11 and 2,000 characters.")
        english_script_check(text)
        return text

    @field_validator("specialty")
    @classmethod
    def specialty_name(cls, value):
        if value is not None and len(value) > 60:
            raise ValueError("Invalid specialty.")
        return public_label(value)


class AgentTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    content: StrictStr

    @field_validator("content")
    @classmethod
    def short(cls, value):
        return value[:600]


class BookingAgentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: StrictStr
    history: list[AgentTurn] = []
    specialty: StrictStr | None = None
    urgency: Literal["urgent", "caution", ""] | None = None
    reply_language: Literal["bn", "en"] | None = None

    @field_validator("message")
    @classmethod
    def request_text(cls, value):
        value = " ".join(value.split())
        if not 2 <= len(value) <= 400:
            raise ValueError("Write your request in 2 to 400 characters.")
        return value

    @field_validator("history")
    @classmethod
    def recent(cls, value):
        return value[-8:]

    @field_validator("specialty")
    @classmethod
    def specialty_name(cls, value):
        if value is not None and len(value) > 60:
            raise ValueError("Invalid specialty.")
        return public_label(value)


class BanglaInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bangla_text: StrictStr

    @field_validator("bangla_text")
    @classmethod
    def valid_text(cls, value):
        text = clean_text(value)
        if not 3 <= len(text) <= 1500:
            raise ValueError("Use a Bangla symptom description between 3 and 1,500 characters.")
        if not any(c.isalpha() and BENGALI.match(c) for c in text):
            raise ValueError("Please type symptoms in Bangla, or choose the English input option.")
        return text


def create_app(settings: Settings | None = None):
    settings = settings or Settings.from_env()
    if settings.model_provider == "hf":
        from .services.remote_models import RemoteModels
        registry = RemoteModels(settings)
    else:
        registry = ModelRegistry(settings)

    @asynccontextmanager
    async def lifespan(app):
        # Start once, in the background so health/loading UI remains available.
        loading = asyncio.create_task(asyncio.to_thread(registry.load))
        yield
        if not loading.done():
            loading.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await loading

    app = FastAPI(title="ShebaRoute specialty guidance", version="1.1.0", lifespan=lifespan)
    app.state.models = registry
    app.state.care_guide = CareGuide.from_settings(settings)
    install_discovery(app, settings)
    # The booking agent uses the same LLM settings as the care guide (CARE_GUIDE_LLM_*).
    speech_key = settings.speech_api_key
    if not speech_key and settings.speech_api_url and settings.care_guide_llm_url \
            and urlsplit(settings.speech_api_url).netloc == urlsplit(settings.care_guide_llm_url).netloc:
        speech_key = settings.care_guide_llm_key  # same provider (e.g. Groq): reuse its key
    app.state.cloud_speech = CloudSpeech(settings.speech_api_url, speech_key, settings.speech_api_model)
    # LLM translation (same endpoint as the care guide) unless TRANSLATION_LLM=off; M2M100 stays as backup.
    use_llm = os.getenv("TRANSLATION_LLM", "on").strip().lower() not in ("off", "0", "false", "no")
    app.state.llm_translator = LLMTranslator(settings.care_guide_llm_url, settings.care_guide_llm_key,
                                             settings.care_guide_llm_model) if use_llm else LLMTranslator()

    def translate_to_english(bangla: str) -> str:
        if app.state.llm_translator.configured:
            try:
                return app.state.llm_translator.to_english(bangla)
            except TranslationError as error:
                logging.getLogger(__name__).warning("LLM translation unavailable (%s); using M2M100.", error)
        return registry.run("text_translation", "translate", bangla)

    def translate_to_bangla(english: str) -> str:
        if app.state.llm_translator.configured:
            try:
                return app.state.llm_translator.to_bangla(english)
            except TranslationError as error:
                logging.getLogger(__name__).warning("LLM read-back unavailable (%s); using M2M100.", error)
        return registry.run("text_translation", "to_bangla", english)

    def listen_in_cloud(path: str, places: bool = False) -> tuple[str, str, str]:
        """(Bangla as heard, Bangla with misheard words fixed, English). places: expect Dhaka area names and times."""
        heard = app.state.cloud_speech.transcribe_bangla(path, BOOKING_HINT if places else VOCABULARY_HINT)
        if app.state.llm_translator.configured:
            try:  # fix misheard words (বোমি -> বমি), then translate; the patient checks both
                context = booking_speech_context(app.state.booking_agent.areas()) if places else ""
                return heard, *app.state.llm_translator.speech_to_english(heard, context)
            except TranslationError as error:
                logging.getLogger(__name__).warning("LLM speech clean-up unavailable (%s).", error)
        return heard, heard, translate_to_english(heard)

    app.state.booking_agent = BookingAgent(app.state.demo_doctors, settings.care_guide_llm_url,
                                           settings.care_guide_llm_key, settings.care_guide_llm_model)

    install_voice(app, settings, listen_in_cloud, translate_to_english)

    @app.exception_handler(ServiceError)
    async def service_error(request, error):
        return JSONResponse({"error": {"code": error.code, "message": error.message}}, status_code=error.status)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, error):
        message = error.errors()[0].get("msg", "Please check your input.").removeprefix("Value error, ")
        return JSONResponse({"error": {"code": "invalid_input", "message": message}}, status_code=422)

    @app.exception_handler(Exception)
    async def unexpected_error(request, error):
        logger.exception("Unhandled API error", exc_info=error)
        return JSONResponse({"error": {"code": "inference_failed", "message": "The service could not complete this request. Please try again."}}, status_code=500)

    @app.middleware("http")
    async def headers_and_limits(request: Request, call_next):
        length = request.headers.get("content-length")
        try:
            too_large = length is not None and int(length) > settings.max_upload_bytes + 65536
        except ValueError:
            return JSONResponse({"error": {"code": "invalid_input", "message": "Invalid request size."}}, status_code=400)
        if too_large:
            return JSONResponse({"error": {"code": "upload_too_large", "message": f"Recordings must be {settings.max_upload_bytes // (1024 * 1024)} MB or smaller on this deployment."}}, status_code=413)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "microphone=(self), geolocation=(self)"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/health")
    def health():
        result = registry.health()
        result["discovery"] = {"google_places_configured": bool(settings.google_places_api_key),
                               "google_maps_configured": bool(settings.google_maps_browser_key),
                               "demo_doctors": app.state.demo_doctors.health()}
        result["care_guide"] = app.state.care_guide.health()
        result["booking_agent"] = app.state.booking_agent.health()
        result["cloud_speech"] = app.state.cloud_speech.health()
        result["call_agent"] = app.state.call_agent.planner.health()
        result["llm_translation"] = app.state.llm_translator.health()
        return result

    @app.post("/api/agent/booking")
    async def booking_agent(payload: BookingAgentInput, request: Request):
        origin = request.headers.get("origin")
        if request.headers.get("sec-fetch-site") == "cross-site" or (origin and urlsplit(origin).netloc != request.url.netloc):
            raise ServiceError("Use the booking assistant from this website.", "invalid_origin", 403)
        return await run_in_threadpool(app.state.booking_agent.run, payload.message,
                                       [turn.model_dump() for turn in payload.history], payload.specialty, payload.urgency,
                                       payload.reply_language)

    @app.post("/api/care-guide")
    async def care_guide(payload: CareGuideInput):
        # Pure retrieval over a small local index: no ML model needed, so it also works on Vercel.
        return await run_in_threadpool(app.state.care_guide.build, payload.english_symptoms, payload.specialty, payload.urgency)

    @app.post("/api/predict")
    async def predict(payload: EnglishInput):
        return public_prediction(await run_in_threadpool(registry.run, "classifier", "predict", payload.english_symptoms))

    @app.post("/api/translate")
    async def translate(payload: BanglaInput):
        text = await run_in_threadpool(translate_to_english, payload.bangla_text)
        return {"english_text": text, "source_language": "bn", "target_language": "en", "requires_review": True,
                "review_hints": review_hints(payload.bangla_text, text)}

    @app.post("/api/readback")
    async def readback(payload: ReadbackInput):
        text = await run_in_threadpool(translate_to_bangla, payload.english_text)
        return {"bangla_text": text, "source_language": "en", "target_language": "bn"}

    @app.post("/api/transcribe")
    async def transcribe(file: UploadFile = File(...), purpose: str | None = Form(None)):
        temporary = None
        try:
            suffix = Path(file.filename or "").suffix.lower()
            if suffix not in ALLOWED_AUDIO:
                raise ServiceError("Unsupported audio format. Use WAV, MP3, M4A, WebM, OGG, FLAC, AAC or Opus.", "unsupported_audio", 415)
            cloud = app.state.cloud_speech
            if not cloud.configured:
                registry.get("speech")  # the app's own Whisper must be ready
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as output:
                temporary = Path(output.name)
                total = 0
                while chunk := await file.read(1024 * 1024):
                    total += len(chunk)
                    if total > settings.max_upload_bytes:
                        raise ServiceError(f"Recordings must be {settings.max_upload_bytes // (1024 * 1024)} MB or smaller on this deployment.", "upload_too_large", 413)
                    output.write(chunk)
            if total == 0:
                raise ServiceError("The recording is empty. Record your symptoms first.", "empty_audio")
            if cloud.accepts(str(temporary)):
                # Cloud Whisper writes the Bangla words; our own translator makes the English.
                # Any failure falls through to the app's own Whisper below.
                try:
                    _, bangla, english = await run_in_threadpool(listen_in_cloud, str(temporary), purpose == "booking")
                    return {"english_text": english, "bangla_text": bangla, "speech_model": cloud.model,
                            "source_language": "bn", "target_language": "en", "requires_review": True,
                            "review_hints": [f"We heard (in Bangla): {bangla}"] + review_hints(bangla, english),
                            "next_step": "Review, edit and confirm the English before requesting specialty prediction."}
                except (CloudSpeechError, ServiceError) as error:
                    logging.getLogger(__name__).warning("Cloud speech unavailable (%s); using the app's own Whisper.", error)
            registry.get("speech")
            if hasattr(registry, "start_speech_job"):
                job = await run_in_threadpool(registry.start_speech_job, str(temporary))
                return JSONResponse(job, status_code=202)
            text = await run_in_threadpool(registry.run, "speech", "transcribe", str(temporary))
            return {"english_text": text, "source_language": "bn", "target_language": "en", "requires_review": True,
                    "review_hints": ["Check that the English matches what you said: symptoms, body location, numbers, duration and negative words such as 'no' or 'not'. Voice translation can make mistakes."],
                    "next_step": "Review, edit and confirm the English before requesting specialty prediction."}
        finally:
            await file.close()
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    @app.get("/api/inference-jobs/{job_id}")
    async def inference_job(job_id: str):
        if not hasattr(registry, "speech_job"):
            raise ServiceError("Recording jobs are used only by the hosted model service.", "job_unavailable", 404)
        result = await run_in_threadpool(registry.speech_job, job_id)
        return JSONResponse(result, status_code=202 if result.get("status") in ("queued", "running") else 200)

    frontend = ROOT / "frontend"
    app.mount("/assets", StaticFiles(directory=frontend), name="assets")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(frontend / "index.html")

    @app.get("/symptoms", include_in_schema=False)
    def symptoms():
        return FileResponse(frontend / "symptoms.html")

    @app.get("/call", include_in_schema=False)
    def call_page():
        return FileResponse(frontend / "call.html")

    @app.get("/partner", include_in_schema=False)
    def partner_page():
        return FileResponse(frontend / "partner.html")

    @app.get("/privacy", include_in_schema=False)
    @app.get("/terms", include_in_schema=False)
    def legal():
        return FileResponse(frontend / "legal.html")

    return app


app = create_app()
