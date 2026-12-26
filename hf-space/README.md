---
title: ShebaRoute Model API
emoji: 🩺
colorFrom: orange
colorTo: gray
sdk: gradio
sdk_version: 6.16.0
app_file: app.py
python_version: '3.12'
startup_duration_timeout: 1h
pinned: false
---

# ShebaRoute model service

Based on the updated user-uploaded CareRoute.zip. Run this folder on the existing
Gradio / Blank / ZeroGPU Space `Sanjida6464/shebaroute-model-api`.

Space Settings:

- Variable `MODEL_REPO_ID=Sanjida6464/speciality_biomedbert`
- Secret `MODEL_TOKEN`: read access to that private trained model repository.
- Optional `MODEL_REVISION`: exact model-repository commit SHA; default `main`.
- Optional `LOAD_SERVICES=classifier,speech,text_translation` (default all).

Upload **this folder's contents** to the Space root, including the entire `backend`
folder and `jobs.py`. Do not upload the full website project to the Space.

The trained classifier is loaded once from its complete saved export and placed
on CUDA at startup, then called through ZeroGPU. Saved tokenizer, labels, 256-token
limit, preprocessing, word-removal explanation and urgent-rule output are preserved.
Whisper medium CPU INT8 translates Bangla microphone speech directly to English.
M2M100 CPU handles typed Bangla → English and the existing English → Bangla readback.
No training, weights editing, hardcoded label replacement or fake inference occurs.

Gradio APIs: `/health`, `/predict`, `/translate`, `/readback`, `/transcribe`,
`/start_transcribe`, `/job_status`. They are not FastAPI `/api/*` endpoints.
The Vercel adapter in the parent project preserves those website URLs.

Speech jobs allow Vercel to poll without holding one request open throughout a
long CPU transcription. Job handles are unguessable and short lived; results
expire 30 minutes after completion and are lost on Space restart. Audio work
copies are removed after each request/job. Gradio upload-cache files expire
after approximately ten minutes while the app is running. No appointments or
patient contact details belong in this public inference service.

The app runs every model on the CPU, so the daily GPU quota does not apply to it.
Free ZeroGPU has queues and daily GPU quotas; it is not guaranteed always on.
Private model weights are not included in this source package. See the parent
`START_DEPLOYMENT.md` for the browser upload and real inference checks.
