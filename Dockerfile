# ShebaRoute: one CPU container with all three models.
# Built for Hugging Face Spaces (Docker, free CPU basic: 2 vCPU, 16 GB RAM), works on any Docker host.
FROM python:3.11-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg libgomp1 \
 && rm -rf /var/lib/apt/lists/*

# Hugging Face Spaces runs the container as uid 1000.
RUN useradd -m -u 1000 user
ENV HOME=/home/user \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/app/.cache/huggingface
WORKDIR /app

# CPU-only torch keeps the image ~2 GB smaller than the default CUDA build.
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --index-url https://download.pytorch.org/whl/cpu "torch>=2.6,<3" \
 && pip install -r backend/requirements.txt

# Download the public translation and speech models into the image, so a cold start
# does not fetch 3.5 GB. (The trained specialty model is copied with the code below.)
ARG WHISPER_MODEL=medium
RUN python -c "from faster_whisper.utils import download_model; download_model('${WHISPER_MODEL}')" \
 && python -c "from transformers import M2M100Tokenizer, M2M100ForConditionalGeneration as M; \
M2M100Tokenizer.from_pretrained('facebook/m2m100_418M', token=False); \
M.from_pretrained('facebook/m2m100_418M', token=False, use_safetensors=False)"

COPY backend backend
COPY frontend frontend
COPY scripts scripts
# Bookings are written to backend/data; give the app user write access.
RUN chown -R user:user /app/backend/data /app/.cache

USER user
ENV LOAD_MODELS=1 \
    WHISPER_MODEL=${WHISPER_MODEL} \
    PLACES_DEMO=1 \
    COOKIE_SECURE=1 \
    CPU_THREADS=2 \
    HF_HUB_OFFLINE=1 \
    PORT=7860
EXPOSE 7860
CMD ["sh", "-c", "uvicorn backend.app.main:app --host 0.0.0.0 --port ${PORT}"]
