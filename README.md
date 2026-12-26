# ShebaRoute (formerly CareRoute) — Windows CPU edition

**Deploying the updated project? Start with [START_DEPLOYMENT.md](START_DEPLOYMENT.md) for the current Hugging Face + Vercel route.**

Run directly in Windows Python. No Docker, WSL or IndicTransToolkit is required.

## Start in VS Code

1. Install 64-bit Python 3.11 or 3.12.
2. Open this `care-route` folder in VS Code. Keep your original trained model files in `backend/models/speciality_biomedbert/`.
3. Open Terminal → New Terminal and run:

```powershell
.\setup_windows.bat
.\start_windows.bat
```

Open **http://127.0.0.1:8000/symptoms** for the larger symptom form. The landing page is http://127.0.0.1:8000. First startup downloads the public pretrained speech/text models. No Hugging Face login or model-access approval is needed for the default translator.

**Keep your existing trained export, private `.env`, and populated `backend/data/demo_appointments.csv` when merging this source into your copy.** The release appointment CSV is empty.


## Included functionality


- Original trained BiomedBERT classification with its own saved labels/tokenizer, CPU inference and 256-token input limit. No retraining or weight modification.
- English input directly to BiomedBERT.
- Bangla text translated using `facebook/m2m100_418M`, a built-in Transformers model with source `bn` and forced target `en`.
- Microphone-only Bangla audio translated directly to English by Whisper medium INT8 CPU (`language="bn", task="translate"`), followed by editable English review before prediction. Voice bypasses M2M100. No audio-file upload or playback widget.
- Larger dedicated `/symptoms` page and the original cream/ink/burnt-orange design.
- **Bangla voice, two engines:** optionally Whisper Large v3 on Groq writes down the Bangla words, which the app's own M2M100 translates; it falls back automatically to the app's own Whisper medium on the Space. Works on the symptom page and in the booking assistant (speak Bangla, type Bangla or type English). See [VOICE.md](VOICE.md).
- **AI booking assistant (agent):** in Step 3, the patient says when, where and what budget suit them; an LLM agent searches doctors and free slots with tools, shows each step, and proposes one appointment that the patient reviews and confirms in the normal booking form. It never books on its own, never sees the symptoms, and sends urgent cases to 999. See [BOOKING_AGENT.md](BOOKING_AGENT.md).
- **Bangla call agent (simulated phone):** `/call` is a button phone for people who cannot read or type. It checks for emergencies on every turn, asks yes/no questions by key press, and requests a booking or hands over to a person. Calls, SMS and 999 transfer are simulated. See [CALL_AGENT.md](CALL_AGENT.md).
- **Cited Bangla care guide (RAG):** after the specialty result, an LLM writes warning signs, self-care, what to avoid and what to tell the doctor from passages retrieved from WHO/NHS sources, in Bangla and English. Every sentence is cited and checked against its source, and the guide never names a disease. Needs an LLM key (Groq's free plan works). See [CARE_GUIDE.md](CARE_GUIDE.md).
- Real Google Places hospital discovery, fictional Bangladeshi-style profiles with Dhaka chamber addresses, cherry-red CSV appointment requests, request history/cancellation and double-booking prevention. Optional existing partner inbox; no payment integration.


[CPU_SETUP.md](CPU_SETUP.md) contains complete setup, model-folder requirements, manual commands and translation checks. [DISCOVERY_SETUP.md](DISCOVERY_SETUP.md) covers Google keys and CSV demo features. [VERIFICATION.md](VERIFICATION.md) records completed checks and limitations. [DEPLOYMENT_CHANGES.md](DEPLOYMENT_CHANGES.md) lists source changes in this release.

The new text translator simplifies Windows installation. Its accuracy and speed must still be measured on your Bangla symptom examples. Model scores are not clinical probabilities, and predictions are not diagnoses or emergency triage.

## Checks

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe scripts/check_cpu_translation.py
```

The second command loads the actual translation model. Automated contract tests use isolated fixtures only, never production fallback results. Actual translation accuracy, trained-model inference, microphone hardware, Google keys and visual browser rendering require local verification.


