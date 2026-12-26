"""Inference-only Space built from the user's updated ShebaRoute backend."""
import os

os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("GRADIO_TEMP_DIR", "/tmp/shebaroute-gradio")

import spaces  # Must precede torch for ZeroGPU startup CUDA emulation.
import torch
import gradio as gr
import logging
import re
import shutil
import tempfile
import threading
from functools import wraps
from pathlib import Path
from huggingface_hub import snapshot_download
from backend.app.errors import ServiceError
from backend.app.text import clean_text, english_script_check, BENGALI
from backend.app.services.classifier import SpecialtyClassifier
from backend.app.services.translation import BanglaTranslator
from backend.app.services.speech import BanglaSpeechTranslator
from backend.app.translation_review import review_hints
from jobs import SpeechJobs

logger = logging.getLogger("shebaroute-space")
logging.basicConfig(level=logging.INFO)
torch.set_num_threads(2)
models = {}
states = {}
cpu_lock = threading.Lock()
SERVICES = ("classifier", "speech", "text_translation")
enabled = {n.strip() for n in os.environ.get("LOAD_SERVICES", ",".join(SERVICES)).split(",")}


def classifier_factory():
    repo = os.environ.get("MODEL_REPO_ID", "").strip()
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise ValueError("Set MODEL_REPO_ID to the private trained model repository ID.")
    folder = snapshot_download(repo, token=os.environ.get("MODEL_TOKEN") or False,
        revision=os.environ.get("MODEL_REVISION", "main"), allow_patterns=[
            "config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json",
            "special_tokens_map.json", "vocab.txt", "added_tokens.json",
        ])
    # Use the actual saved classifier/tokenizer unchanged; labels come from its config.
    # On the CPU: one prediction takes well under a second, and ZeroGPU's daily quota cannot stop the app.
    return SpecialtyClassifier(Path(folder), "cpu")


factories = {
    "classifier": classifier_factory,
    "text_translation": lambda: BanglaTranslator("facebook/m2m100_418M", "cpu"),
    "speech": lambda: BanglaSpeechTranslator("medium", "cpu", "int8", 60, 2),
}
for name in SERVICES:
    if name not in enabled:
        states[name] = {"status": "disabled", "message": "Disabled by LOAD_SERVICES."}
        continue
    try:
        models[name] = factories[name]()
        states[name] = {"status": "ready", "message": "Ready."}
        logger.info("%s ready", name)
    except Exception as exc:
        states[name] = {"status": "error", "message": f"{name} failed to load ({type(exc).__name__}). Check model files, permissions and build dependencies, then restart."}
        logger.error("%s initialization failed: %s", name, type(exc).__name__)


def error(message, code="invalid_input", status=422):
    return {"error": {"code": code, "message": message}, "status_code": status}


def guarded(fn):
    @wraps(fn)
    def call(*args):
        try:
            return fn(*args)
        except ServiceError as exc:
            return error(exc.message, exc.code, exc.status)
        except Exception as exc:
            logger.error("Inference request failed: %s", type(exc).__name__)
            if "quota" in str(exc).lower():
                return error("Hugging Face GPU quota is exhausted. Try again after its quota resets.", "gpu_quota", 429)
            return error("The model service could not complete the request. Retry or check the Space logs.", "inference_failed", 503)
    return call


def require(name):
    if name not in models:
        raise ServiceError(states[name]["message"], "service_unavailable", 503)
    return models[name]


def health():
    ready = all(s["status"] == "ready" for s in states.values())
    classifier = models.get("classifier")
    return {"status": "ready" if ready else "degraded", "ready": ready, "models": states,
        "classifier_tag": "speciality_biomedbert", "max_tokens": 256,
        "inference_device": "CPU", "cpu_threads": 2,
        "text_translation_model": "facebook/m2m100_418M", "speech_model": "medium",
        "speech_task": "translate", "speech_pipeline": "Bangla audio -> Whisper direct English translation -> English review",
        "id2label": {str(k): v for k, v in classifier.labels.items()} if classifier else {},
        "features": ["word_removal_explanation", "urgent_rules", "bangla_readback", "speech_jobs"]}


@spaces.GPU(duration=1)
def zero_gpu_marker():
    """Never called. A ZeroGPU Space refuses to start without one GPU function."""


@guarded
def predict(english_symptoms):
    if not isinstance(english_symptoms, str):
        raise ServiceError("Enter an English symptom description.")
    text = clean_text(english_symptoms)
    if not 11 <= len(text) <= 2000:
        raise ServiceError("Use an English symptom description between 11 and 2,000 characters.")
    require("classifier").guard.check(text)
    return require("classifier").predict(text)


@guarded
def translate(bangla_text):
    if not isinstance(bangla_text, str):
        raise ServiceError("Enter your symptoms in Bangla.")
    text = clean_text(bangla_text)
    if not 3 <= len(text) <= 1500 or not any(c.isalpha() and BENGALI.match(c) for c in text):
        raise ServiceError("Use a Bangla symptom description between 3 and 1,500 characters.")
    with cpu_lock:
        english = require("text_translation").translate(text)
    return {"english_text": english, "source_language": "bn", "target_language": "en",
            "requires_review": True, "review_hints": review_hints(text, english)}


@guarded
def readback(english_text):
    if not isinstance(english_text, str):
        raise ServiceError("Enter an English description.")
    text = clean_text(english_text)
    if not 3 <= len(text) <= 2000:
        raise ServiceError("Use an English description between 3 and 2,000 characters.")
    english_script_check(text)
    with cpu_lock:
        bangla = require("text_translation").to_bangla(text)
    return {"bangla_text": bangla, "source_language": "en", "target_language": "bn"}


def validate_audio(path):
    require("speech")
    if not path or not Path(path).is_file() or Path(path).stat().st_size == 0:
        raise ServiceError("The recording is empty. Record your symptoms first.", "empty_audio")
    if Path(path).stat().st_size > 15 * 1024 * 1024:
        raise ServiceError("Recording must be 15 MB or smaller.", "upload_too_large", 413)


@guarded
def transcribe(audio):
    validate_audio(audio)
    with tempfile.TemporaryDirectory(prefix="shebaroute-audio-") as temp:
        copy = Path(temp) / ("voice" + Path(audio).suffix)
        shutil.copyfile(audio, copy)
        with cpu_lock:
            english = require("speech").transcribe(str(copy))
    return {"english_text": english, "source_language": "bn", "target_language": "en", "requires_review": True,
        "review_hints": ["Check symptoms, body location, numbers, duration and negative words such as 'no' or 'not'. Voice translation can make mistakes."],
        "next_step": "Review, edit and confirm the English before requesting specialty prediction."}


@guarded
def transcribe_both(audio):
    """Call agent: English plus the Bangla words, so the urgent rules can check both."""
    validate_audio(audio)
    with tempfile.TemporaryDirectory(prefix="shebaroute-audio-") as temp:
        copy = Path(temp) / ("voice" + Path(audio).suffix)
        shutil.copyfile(audio, copy)
        with cpu_lock:
            heard = require("speech").transcribe_both(str(copy))
    return {"english_text": heard["english"], "bangla_text": heard["bangla"], "source_language": "bn", "target_language": "en"}


speech_jobs = SpeechJobs(transcribe)
call_jobs = SpeechJobs(transcribe_both)


@guarded
def start_transcribe(audio):
    validate_audio(audio)
    return speech_jobs.start(audio)


@guarded
def start_call_transcribe(audio):
    validate_audio(audio)
    return call_jobs.start(audio)


def fill_review(result):
    return result.get("english_text", ""), False, None


def predict_reviewed(text, confirmed):
    if not confirmed:
        return error("Review the English and tick the confirmation box first.")
    return predict(text)


with gr.Blocks(title="ShebaRoute · Model service", delete_cache=(60, 600)) as demo:
    gr.Markdown("# ShebaRoute · Model service\nDeployment tester for the updated website: saved BiomedBERT, Bangla readback, explanations and existing urgent-symptom rules.")
    gr.Markdown("Experimental suggestions, not medical diagnoses or a substitute for professional consultation. Use invented test symptoms without identifying information.")
    status = gr.JSON(value=health(), label="Loaded services and actual saved specialty labels")
    refresh = gr.Button("Refresh status")
    with gr.Tabs():
        with gr.Tab("Type in Bangla"):
            bangla = gr.Textbox(label="বাংলায় আপনার উপসর্গ লিখুন", lines=3)
            translate_button = gr.Button("Translate Bangla text")
            translated = gr.JSON(label="Translation response")
        with gr.Tab("Speak in Bangla"):
            gr.Markdown("Microphone only. Maximum 60 seconds; try 5–15 seconds for the demo. Whisper medium runs on CPU.")
            audio = gr.Audio(sources=["microphone"], type="filepath", format="wav")
            voice_button = gr.Button("Translate Bangla speech")
            spoken = gr.JSON(label="Speech response")
    english = gr.Textbox(label="Type English directly, or review/edit the translation here", lines=4)
    readback_button = gr.Button("Read this back in Bangla")
    bangla_readback = gr.JSON(label="Bangla readback")
    reviewed = gr.Checkbox(label="I reviewed the English symptom description.")
    predict_button = gr.Button("Find Doctor Specialty", variant="primary")
    result = gr.JSON(label="Actual predictions, word explanation and existing guidance")
    # Separate API buttons preserve the website's existing JSON contract.
    with gr.Column(visible=False):
        api_predict = gr.Button("API predict")
        api_start = gr.Button("API start speech job")
        job_id = gr.Textbox()
        api_job = gr.Button("API speech job status")
        api_call_start = gr.Button("API start call speech job")
        api_call_job = gr.Button("API call speech job status")
        job_result = gr.JSON()
    refresh.click(health, outputs=status, api_name="health", queue=False)
    api_predict.click(predict, inputs=english, outputs=result, api_name="predict")
    predict_button.click(predict_reviewed, inputs=[english, reviewed], outputs=result, api_name=False)
    translate_button.click(translate, inputs=bangla, outputs=translated, api_name="translate").then(
        fill_review, inputs=translated, outputs=[english, reviewed, result], api_name=False)
    voice_button.click(transcribe, inputs=audio, outputs=spoken, api_name="transcribe").then(
        fill_review, inputs=spoken, outputs=[english, reviewed, result], api_name=False)
    readback_button.click(readback, inputs=english, outputs=bangla_readback, api_name="readback")
    english.input(lambda: (False, None), outputs=[reviewed, result], api_name=False, queue=False)
    api_start.click(start_transcribe, inputs=audio, outputs=job_result, api_name="start_transcribe", queue=False)
    api_job.click(speech_jobs.status, inputs=job_id, outputs=job_result, api_name="job_status", queue=False)
    api_call_start.click(start_call_transcribe, inputs=audio, outputs=job_result, api_name="start_call_transcribe", queue=False)
    api_call_job.click(call_jobs.status, inputs=job_id, outputs=job_result, api_name="call_job_status", queue=False)

if __name__ == "__main__":
    demo.queue(max_size=10, default_concurrency_limit=1).launch(
        server_name="0.0.0.0", server_port=7860, ssr_mode=False,
        max_file_size="15mb", show_error=False)
