import os
import logging
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TRANSLATION_MODEL = "facebook/m2m100_418M"
LEGACY_TRANSLATION_MODELS = {"ai4bharat/indictrans2-indic-en-dist-200M", "Helsinki-NLP/opus-mt-bn-en"}


def translation_model_from_env():
    configured = os.getenv("TEXT_TRANSLATION_MODEL", DEFAULT_TRANSLATION_MODEL).strip()
    if configured in LEGACY_TRANSLATION_MODELS:
        logging.getLogger(__name__).warning("Migrating the previous translation-model setting to the native Windows M2M100 service.")
        return DEFAULT_TRANSLATION_MODEL
    return configured or DEFAULT_TRANSLATION_MODEL


@dataclass(frozen=True)
class Settings:
    model_dir: Path
    model_device: str
    whisper_device: str
    whisper_compute_type: str
    whisper_model: str
    text_translation_model: str
    load_models: bool
    max_upload_bytes: int = 15 * 1024 * 1024
    max_audio_seconds: int = 60
    max_tokens: int = 256
    google_places_api_key: str = ""
    google_maps_browser_key: str = ""
    google_maps_map_id: str = "DEMO_MAP_ID"
    data_dir: Path = ROOT / "backend/data"
    cookie_secure: bool = False
    cpu_threads: int = 4
    # Which model services to start. All three by default; e.g. LOAD_SERVICES=classifier
    # runs specialty predictions without downloading the voice and translation models.
    load_services: tuple = ("classifier", "speech", "text_translation")
    # Access code for the partner hospital inbox (/partner). Empty = inbox switched off.
    partner_access_code: str = ""
    # Without Google keys, show fictional Dhaka hospitals on a free OpenStreetMap (demo only).
    places_demo: bool = False

    # Hosted deployment: Vercel orchestrates; Hugging Face performs inference.
    model_provider: str = "local"
    hf_space_id: str = "Sanjida6464/shebaroute-model-api"
    hf_api_token: str = ""
    # Public model repository to run inside the app when the Space cannot answer. Empty = off.
    in_app_model_repo: str = ""
    appointments_dataset: str = ""
    appointments_token: str = ""
    # Default: read-only doctor CSV + demo confirmation, with no request storage.
    appointments_mode: str = "demo"
    # LLM for the cited care guide (any OpenAI-compatible chat endpoint, e.g. Groq).
    # Empty = no care guide is shown; retrieval still runs. Never commit the key.
    care_guide_llm_url: str = ""
    care_guide_llm_key: str = ""
    care_guide_llm_model: str = ""
    # Optional cloud Bangla speech (e.g. Groq Whisper Large v3). Empty URL = off; the app's own
    # Whisper is used. The key falls back to CARE_GUIDE_LLM_KEY when both use the same provider.
    speech_api_url: str = ""
    speech_api_key: str = ""
    speech_api_model: str = ""
    # Phone call agent (/call). The LLM planner reuses the care guide's endpoint; off = rules only.
    call_planner_llm: bool = True
    # Signs the call state sent between turns. Needed on several servers without any other key.
    voice_state_secret: str = ""
    # Access code for the health workers' review queue. Empty = switched off.
    review_access_code: str = ""
    sms_mode: str = "demo"

    @classmethod
    def from_env(cls):
        return cls(
            model_dir=Path(os.getenv("CLASSIFIER_MODEL_DIR", str(ROOT / "backend/models/speciality_biomedbert"))).expanduser().resolve(),
            model_device="cpu",
            model_provider=os.getenv("MODEL_PROVIDER", "hf" if os.getenv("VERCEL") else "local"),
            hf_space_id=os.getenv("HF_SPACE_ID", "Sanjida6464/shebaroute-model-api"),
            hf_api_token=os.getenv("HF_API_TOKEN", ""),
            in_app_model_repo=os.getenv("IN_APP_MODEL_REPO", "").strip(),
            appointments_dataset=os.getenv("APPOINTMENTS_DATASET_ID", ""),
            appointments_token=os.getenv("APPOINTMENTS_HF_TOKEN", ""),
            appointments_mode=os.getenv("APPOINTMENTS_MODE", "demo").strip().lower(),
            max_upload_bytes=4 * 1024 * 1024 if os.getenv("MODEL_PROVIDER") == "hf" or os.getenv("VERCEL") else 15 * 1024 * 1024,
            whisper_device="cpu",
            whisper_compute_type="int8",
            whisper_model=os.getenv("WHISPER_MODEL", "medium"),
            text_translation_model=translation_model_from_env(),
            load_models=os.getenv("LOAD_MODELS", "1") == "1",
            google_places_api_key=os.getenv("GOOGLE_PLACES_API_KEY", ""),
            google_maps_browser_key=os.getenv("GOOGLE_MAPS_BROWSER_KEY", ""),
            google_maps_map_id=os.getenv("GOOGLE_MAPS_MAP_ID", "DEMO_MAP_ID"),
            data_dir=Path(os.getenv("DATA_DIR", str(ROOT / "backend/data"))).expanduser().resolve(),
            cookie_secure=os.getenv("COOKIE_SECURE", "0") == "1",
            cpu_threads=max(1, min(int(os.getenv("CPU_THREADS", "4")), os.cpu_count() or 1)),
            max_audio_seconds=60,
            partner_access_code=os.getenv("PARTNER_ACCESS_CODE", "").strip(),
            places_demo=os.getenv("PLACES_DEMO", "0") == "1",
            care_guide_llm_url=os.getenv("CARE_GUIDE_LLM_URL", "").strip(),
            care_guide_llm_key=os.getenv("CARE_GUIDE_LLM_KEY", "").strip(),
            care_guide_llm_model=os.getenv("CARE_GUIDE_LLM_MODEL", "").strip(),
            speech_api_url=os.getenv("SPEECH_API_URL", "").strip(),
            speech_api_key=os.getenv("SPEECH_API_KEY", "").strip(),
            speech_api_model=os.getenv("SPEECH_API_MODEL", "").strip(),
            call_planner_llm=os.getenv("CALL_PLANNER_LLM", "on").strip().lower() not in ("off", "0", "false", "no"),
            voice_state_secret=os.getenv("VOICE_STATE_SECRET", "").strip(),
            review_access_code=os.getenv("REVIEW_ACCESS_CODE", "").strip(),
            sms_mode=os.getenv("SMS_MODE", "demo").strip().lower(),
            load_services=tuple(n.strip() for n in os.getenv("LOAD_SERVICES", "classifier,speech,text_translation").split(",") if n.strip()),
        )
