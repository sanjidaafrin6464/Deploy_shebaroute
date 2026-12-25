"""HTTP side of the call agent. The browser phone (/call) uses it now; a licensed IVR/SIP
provider's webhooks can use the same three calls later.

POST /api/voice/start  {phone, area?}                  -> first lines + call_token
POST /api/voice/turn   call_token + digit|text|file    -> next lines + new call_token
POST /api/voice/end    {call_token}                    -> caller hung up
"""
from __future__ import annotations

import logging
import re
import secrets
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, File, Form, Request, UploadFile
from pydantic import BaseModel, ConfigDict, StrictStr, field_validator
from starlette.concurrency import run_in_threadpool

from .agent.catalogue import Places, Questions, Symptoms, has_bangla
from .agent.planner import Planner
from .agent.runner import CallRunner
from .agent.state import CONSENT, ENDED, AREA, SPOKEN, URGENT, TokenSigner
from .agent.tools import Tools
from .config import ROOT
from .discovery_api import AppointmentInput
from .errors import ServiceError
from .services.call_log import call_log_from
from .services.cloud_speech import CloudSpeechError
from .services.sms import sms_from_mode

logger = logging.getLogger(__name__)
ALLOWED_AUDIO = {".wav", ".mp3", ".m4a", ".webm", ".ogg", ".opus", ".flac", ".aac", ".mp4"}
# The caller can fix these by speaking again; any other speech error is ours.
CALLER_CAN_RETRY = {"unclear_audio", "empty_audio", "invalid_audio", "audio_too_long", "english_required"}
CLIPS = ROOT / "frontend" / "audio" / "bn"
MAX_TEXT = 600
# The hosted model service sleeps when unused. Wait this long for it before a person takes over.
WAKE_SECONDS = 35
ASLEEP = {"service_unavailable", "model_service_unavailable", "model_timeout"}


class StartInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    phone: StrictStr
    area: StrictStr | None = None  # the caller's saved area, if known

    _phone = field_validator("phone")(AppointmentInput.phone_number.__func__)

    @field_validator("area")
    @classmethod
    def short(cls, value):
        return value[:60] if value else None


class EndInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    call_token: StrictStr


def install_voice(app, settings, listen_in_cloud, translate_to_english):
    # Look-up tables ship with the app; DATA_DIR may point elsewhere for bookings.
    data = ROOT / "backend" / "data"
    places = Places(data)
    places.add_doctor_areas(app.state.demo_doctors.items.values())
    planner = Planner(settings.care_guide_llm_url, settings.care_guide_llm_key, settings.care_guide_llm_model) \
        if settings.call_planner_llm else Planner()
    # Late lookup, so tests and a reloaded registry are respected.
    classify = lambda text: when_awake(lambda: app.state.models.run("classifier", "predict", text))
    tools = Tools(Symptoms(data), Questions(data), places, classify, app.state.demo_doctors, app.state.appointments,
                  sms_from_mode(settings.sms_mode))
    runner = app.state.call_agent = CallRunner(tools, planner)
    calls = app.state.call_log = call_log_from(settings)
    # Every server instance must agree on this key: use the setting, else another server-side key.
    # Demo mode may have no key at all, and Vercel's copies of the app share no memory, so a random key
    # would cut calls off mid-way. There a fixed one is enough: nothing is saved, so a forged token gains nothing.
    signer = TokenSigner(settings.voice_state_secret or settings.care_guide_llm_key or settings.appointments_token or settings.hf_api_token
                         or ("demo-calls-save-nothing" if settings.appointments_mode == "demo" else secrets.token_hex(32)))
    router = APIRouter(prefix="/api/voice")

    def when_awake(work):
        """Runs a model call, waiting for the hosted service to wake up instead of dropping the caller."""
        deadline = time.monotonic() + WAKE_SECONDS
        while True:
            try:
                return work()
            except ServiceError as error:
                if settings.model_provider != "hf" or error.code not in ASLEEP or time.monotonic() > deadline:
                    raise
                logger.info("Waiting for the model service (%s).", error.code)
                time.sleep(2)
                app.state.models.health(force=True)  # its last answer is cached for 15 seconds

    def same_origin(request):
        origin = request.headers.get("origin")
        if request.headers.get("sec-fetch-site") == "cross-site" or (origin and urlsplit(origin).netloc != request.url.netloc):
            raise ServiceError("Use the call agent from this website.", "invalid_origin", 403)

    def with_clips(reply):
        """Adds the recorded clip to each part that has one; the page reads the rest aloud or shows it."""
        for part in reply["say"]:
            part["audio"] = f"/assets/audio/bn/{part['id']}.mp3" if (CLIPS / f"{part['id']}.mp3").is_file() else None
        return reply

    def save(state, reply=None):
        if not state.consented:
            return
        try:
            calls.save(state, reply)
        except Exception:  # losing the log must not cut off the caller
            logger.exception("Call record could not be saved")

    def listen(path, stage):
        """{"bangla", "english", "raw"} for a recording; empty texts when it could not be understood."""
        if app.state.cloud_speech.accepts(path):
            try:
                raw, bangla, english = listen_in_cloud(path, stage == AREA)
                return {"raw": raw, "bangla": bangla, "english": english}
            except (CloudSpeechError, ServiceError) as error:
                logger.warning("Cloud speech unavailable for a call (%s); using the app's own Whisper.", error)
        try:
            models = app.state.models
            if hasattr(models, "transcribe_both"):
                return when_awake(lambda: models.transcribe_both(path))
            return models.run("speech", "transcribe_both", path)
        except ServiceError as error:
            if error.code in CALLER_CAN_RETRY:
                return {}
            raise

    def read_text(text):
        """Typed words (the fallback when voice fails). English is optional: the Bangla is always checked."""
        if not has_bangla(text):
            return {"english": text}
        try:
            return {"bangla": text, "english": when_awake(lambda: translate_to_english(text))}
        except ServiceError as error:
            logger.warning("Call continues on the Bangla text alone (%s).", error.code)
            return {"bangla": text}

    @router.post("/start")
    def start(payload: StartInput, request: Request):
        same_origin(request)
        area = places.find(payload.area, payload.area) if payload.area else None
        state, reply = runner.start(payload.phone, area)
        return {**with_clips(reply), "call_token": signer.pack(state)}

    @router.post("/turn")
    async def turn(request: Request, call_token: str = Form(...), digit: str = Form(""), text: str = Form(""),
                   file: UploadFile | None = File(None)):
        same_origin(request)
        text = " ".join(text.split())
        if bool(digit) + bool(text) + (file is not None) != 1:
            raise ServiceError("Send one key press, one text or one recording.", "invalid_input", 422)
        if digit and not re.fullmatch(r"[0-9*#]", digit):
            raise ServiceError("That is not a phone key.", "invalid_input", 422)
        if len(text) > MAX_TEXT:
            raise ServiceError(f"Use at most {MAX_TEXT} characters.", "invalid_input", 422)
        state = signer.unpack(call_token)
        if state.consented and (done := await run_in_threadpool(finished, state.call_id)):
            return {**done, "call_token": call_token}
        audio = await keep_audio(file) if file is not None else None
        try:
            reply = await run_in_threadpool(answer, state, digit, text, audio)
        finally:
            if audio:
                audio.unlink(missing_ok=True)
        return {**reply, "call_token": signer.pack(state)}

    def finished(call_id):
        """A repeated webhook for a call that is over gets the same last reply, and nothing runs twice."""
        try:
            record = calls.load(call_id)
        except Exception:
            logger.warning("Call record could not be read", exc_info=True)
            return None
        return record.get("last_reply") if record and record["stage"] == ENDED else None

    def answer(state, digit, text, audio):
        heard = None
        if not digit and state.stage not in (CONSENT, URGENT, ENDED):  # before consent no words are processed
            try:
                heard = read_text(text) if text else listen(str(audio), state.stage)
            except ServiceError as error:
                reply = with_clips(runner.speech_failed(state, error.code))
                save(state, reply)
                return reply
        reply = with_clips(runner.turn(state, digit, heard))
        save(state, reply)
        return reply

    async def keep_audio(file):
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in ALLOWED_AUDIO:
            raise ServiceError("Unsupported audio format.", "unsupported_audio", 415)
        data = await file.read(settings.max_upload_bytes + 1)
        await file.close()
        if len(data) > settings.max_upload_bytes:
            raise ServiceError("That recording is too large.", "upload_too_large", 413)
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as out:
            out.write(data)
        return Path(out.name)

    @router.post("/end")
    def end(payload: EndInput, request: Request):
        same_origin(request)
        state = signer.unpack(payload.call_token)
        if not (state.consented and finished(state.call_id)):
            runner.hang_up(state)
            save(state)
        return {"call_id": state.call_id, "outcome": state.outcome}

    # ---- Health workers' review queue: urgent and handed-over calls -----------------------
    def reviewer(request):
        if not calls.keeps:
            calls.queue()  # raises: demo mode keeps nothing
        if not settings.review_access_code:
            raise ServiceError("The review queue isn't set up. Set REVIEW_ACCESS_CODE.", "review_not_configured", 503)
        if not secrets.compare_digest(request.headers.get("x-review-code", "").encode(), settings.review_access_code.encode()):
            raise ServiceError("That access code isn't right.", "review_unauthorized", 401)

    @router.get("/reviews")
    def review_queue(request: Request):
        reviewer(request)
        return calls.queue()

    @router.post("/reviews/{call_id}/done")
    def review_done(call_id: str, request: Request):
        same_origin(request)
        reviewer(request)
        return calls.mark_reviewed(call_id)

    app.include_router(router)
