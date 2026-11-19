# Run ShebaRoute directly in Windows Python

This package uses standard Windows-compatible Python dependencies. Docker, WSL and IndicTransToolkit have been removed from the runtime. No GPU is used.

## 1. Put your trained model in the correct folder

Copy the complete original export directly into:

```text
backend/models/speciality_biomedbert/
```

Keep these files together from the same training run:

```text
config.json
model.safetensors
tokenizer.json
tokenizer_config.json
special_tokens_map.json
vocab.txt
```

The app requires the saved config, weights, tokenizer config and tokenizer/vocabulary. Windows can hide file extensions, so a displayed file called `config` may already be `config.json`. Do not accidentally rename it `config.json.json`.

`label_mapping.json`, `training_metadata.json` and `training_args.bin` may remain with the export, but are not used for inference. Labels come from the original `config.id2label`; the inspector checks that the trained classifier head matches its class count. Do not manually change the mapping or mix a 15-class config with 14-class tensors. The model is not bundled in this ZIP and no base checkpoint is substituted.

## 2. Setup once, then start

Install 64-bit Python 3.11 or 3.12. Open the extracted `care-route` folder itself in VS Code, then Terminal → New Terminal. Run:

```powershell
.\setup_windows.bat
.\start_windows.bat
```

Setup creates/reuses `.venv`, installs CPU PyTorch and the requirements, and creates `.env` if absent. It migrates the old default translation-model setting while preserving other values, including Google keys. It does not overwrite model files or appointment rows. If your existing `.env` has `LOAD_MODELS=0`, set it to `1` to enable inference.

Start launches FastAPI with one worker; keep that terminal open. Open:

- Landing page: http://127.0.0.1:8000
- Larger symptom form: http://127.0.0.1:8000/symptoms
- Service status: http://127.0.0.1:8000/api/health

Use Ctrl+C to stop. Later, you only need `start_windows.bat`. The scripts use the virtual environment's Python directly, so you do not need to change PowerShell's script execution policy or activate a PowerShell script. If setup finds an existing `.venv` with an unsupported Python version, rename that environment folder and rerun setup using Python 3.11/3.12.

If you only want a layout/CSV demo, set `LOAD_MODELS=0`. Model actions stay unavailable with no simulated predictions. Restore `1` for real inference.

## Manual setup instead of the helper script

From the project root in PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install "torch>=2.6,<3" --index-url https://download.pytorch.org/whl/cpu
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\.venv\Scripts\python.exe scripts/prepare_local_env.py
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1 --env-file .env
```

Use `py -3.12` for the first command if that is your installed version. Native Linux also works using the same Python packages and a normal `python3 -m venv .venv`; it is not required for Windows users.

## 3. Current environment settings

The supplied `.env.example` includes:

```dotenv
MODEL_DEVICE=cpu
WHISPER_DEVICE=cpu
WHISPER_COMPUTE_TYPE=int8
WHISPER_MODEL=medium
TEXT_TRANSLATION_MODEL=facebook/m2m100_418M
CPU_THREADS=4
LOAD_MODELS=1
```

The backend enforces CPU inference even if old CUDA values remain in `.env`. Older IndicTrans2/OPUS default model values are migrated to M2M100; health shows the effective model. You can point `TEXT_TRANSLATION_MODEL` to a complete local M2M100 folder for offline loading. It is a translation-model path, not the BiomedBERT folder.

The default translator is public: no Hugging Face access request, token or login is required. The translator explicitly downloads without sending an old HF token and uses built-in Transformers classes; no remote custom-model code executes. Its publisher currently distributes PyTorch weights, so the loader uses PyTorch's weights-only loading path and requires PyTorch 2.6 or later. The trained BiomedBERT safetensors loader is unchanged.

Existing installations reuse the same configured Whisper/M2M100 checkpoints and their local cache; switching the task does not require a different model. First startup downloads the pretrained public translation and speech weights; plan for several GB of disk/cache and a stable connection. M2M100's checkpoint is about 1.94 GB. It is larger than the earlier 200M translator: this is an installation simplification, not a guaranteed RAM, speed or accuracy improvement. Prefer 16 GB system RAM for running all three models comfortably; actual requirements depend on the machine. If speech latency is unacceptable, `WHISPER_MODEL=small` trades recognition quality for speed.

Google key variables are unchanged. They are only needed for real hospital search and its map. Doctor profiles no longer have a map sidebar. Predictions and CSV demo bookings can be tested with those keys blank. See DISCOVERY_SETUP.md for Google setup.

## 4. Verify the original export and seed its actual labels

Before a full demo, run:

```powershell
.\.venv\Scripts\python.exe -m backend.app.inspect_model backend/models/speciality_biomedbert --sha256
.\.venv\Scripts\python.exe scripts/seed_demo_doctors.py --force
```

Then restart the server. The first command checks the original weights/config; the second regenerates fictional doctor profiles using actual saved specialty labels. It never changes model weights or deletes appointment rows. Avoid reseeding during active demo bookings.

The bundled catalogue has 75 unique fictional profiles from your supplied 15-label mapping, not labels inspected from unavailable trained weights. Startup prefers the installed real config and rejects a mismatched catalogue. For custom `CLASSIFIER_MODEL_DIR` or `DATA_DIR`, pass the corresponding `--model-dir` / `--output-dir` to the seeder; the seeder reads CLI arguments rather than `.env`.

## Input workflows

| Input | CPU workflow |
|---|---|
| English text | Saved BiomedBERT directly |
| Bangla text | M2M100 `bn` → `en` → editable English → saved BiomedBERT |
| Bangla microphone | Whisper `task=translate`, `language=bn`, CPU INT8 → editable English → saved BiomedBERT |

Whisper never translates typed text. Raw Bangla/audio never enters BiomedBERT. Every translation must be reviewed and confirmed before prediction. Editing a source/preview clears the previous confirmation/results. Voice now uses Whisper's direct English translation task and does not call M2M100. The default speech checkpoint remains medium CPU INT8, with voice activity detection, quiet/empty-audio checks and uncertain-clause rejection. Speak clearly for 10–30 seconds; recording stops after 60 seconds. There is no audio-file picker or player. Microphone permission needs localhost or HTTPS.

Text translation uses source `bn`, forced English language ID, deterministic beam search, FP32 CPU and batch size one. Long input is checked rather than silently truncated. English output is validated. Review hints flag negative wording and numeric details without rewriting the model's output. All services load once; one model request runs at a time to avoid CPU contention.

Do not use Whisper turbo, distil, or English-only checkpoints for this voice-translation workflow. This revision restores direct speech translation; it does not prove better Bangla recognition or medical translation quality. There are no phrase replacements, symptom-specific answer templates or guessed corrections. Test the same spoken examples locally and review the actual English output.

These are experimental translations and specialty suggestions, not diagnoses or emergency triage. Negation, numbers, body location, severity and timing must be checked by the user. No medical accuracy improvement is claimed from changing the model.

## Testing

1. Open `/symptoms`, expand Details and wait for the needed services to become ready.
2. Test a full English symptom sentence; this bypasses the translators.
3. Type a Bangla sentence, translate, edit/check English, confirm and predict.
4. Record Bangla, select Translate Bangla recording, check/edit the English, confirm it and predict. Voice should work even if the typed-text translation service is unavailable.
5. Try silence, a very short recording and denied microphone permission. Use typed Bangla if recognition fails.
6. Test real nearby hospitals with your Google keys. Test demo profiles, a requested slot, browser history, cancellation and double-booking protection. No admin interface or real appointments are present.

Actual translation smoke test (loads the real public model, not a placeholder):

```powershell
.\.venv\Scripts\python.exe scripts/check_cpu_translation.py
```

It prints actual outputs/timings for fixed non-personal Bangla examples. A bilingual human must check their meaning. It is not an accuracy benchmark.

Automated checks:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Optional frontend logic checks require Node.js 18+ (Node is not needed to run the site):

```powershell
npm ci
$env:PYTHON = (Resolve-Path .\.venv\Scripts\python.exe).Path
npm run test:dom
```

These run both pages' JavaScript against the actual FastAPI application with isolated temporary CSV storage in a DOM emulator. Test fixtures establish protocol contracts only and are never production translations, predictions or hospitals. They do not verify visual browser rendering.

## API and data

`POST /api/transcribe` now returns `english_text` with `source_language=bn`, `target_language=en` and `requires_review=true`. The removed intermediate Bangla-transcript response is no longer supported. `POST /api/translate` returns English plus review hints. `POST /api/predict` accepts English and uses the original trained export. `/api/health` reports CPU threads, effective text model and service status. The voice endpoint and frontend were updated together; replace both backend and frontend, restart, then hard-refresh the browser.

Recordings use temporary server files and are deleted after processing. Appointment CSVs contain submitted demo name/phone and remain private. Keep your original `.env`, trained model folder and populated appointment CSV when replacing source files. Name/phone/symptoms/audio are not sent to Google Places.

Sources: [Meta M2M100 model](https://huggingface.co/facebook/m2m100_418M), [Transformers M2M100 interface](https://huggingface.co/docs/transformers/model_doc/m2m_100), [faster-whisper](https://github.com/SYSTRAN/faster-whisper).
