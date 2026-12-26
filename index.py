"""Vercel entrypoint. ML runs remotely; local Windows startup is unchanged."""
import os

os.environ.setdefault("MODEL_PROVIDER", "hf")
os.environ.setdefault("HF_SPACE_ID", "Sanjida6464/shebaroute-model-api")
os.environ.setdefault("IN_APP_MODEL_REPO", "Sanjida6464/speciality_biomedbert")
os.environ.setdefault("COOKIE_SECURE", "1")
os.environ.setdefault("PLACES_DEMO", "1")

from backend.app.main import app
