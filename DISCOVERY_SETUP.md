> **CPU edition:** Use [CPU_SETUP.md](CPU_SETUP.md) for installation and translation/voice setup. The larger symptom form is `/symptoms`; this guide covers Google/CSV configuration.

# Nearby hospitals and demo appointments

This extends the existing FastAPI + HTML/CSS/JavaScript website. All three symptom input workflows remain in place. The trained weights are never edited, retrained or replaced by a base checkpoint. The old fixed 14-class inspection check now validates the class count in the actual saved configuration against the classifier tensors, so your 15-class export can load.

## What is included

- Independent real hospital search and fictional doctor exploration, available below recommendations or through **Explore care**.
- Google Places API (New) Nearby Search, location Text Search and Place Details; a separate Google map for real facilities.
- Radius options 2 / 5 / 10 / 25 km; device location permission or manual location selection; optional ratings, phone, website and directions. Missing Google fields are shown as unavailable. Distances are straight-line estimates. Search returns up to 20 nearby results, not a complete directory or proof of specialty coverage.
- `backend/data/demo_doctors.csv`: 75 unique fictional profiles, five for each of the **15** specialties you supplied. No biographies. Names use invented Bangladeshi-style combinations and all chamber addresses are in Dhaka; profiles remain visibly identified as demo data.
- Full-width doctor cards without a map sidebar; profile dialog, two-week slot picker, cherry-red appointment controls and CSV persistence.
- Burnt-orange **LIVE APPOINTMENT** heading with an adjacent **DEMO BOOKINGS** badge. Every request explicitly states that no real doctor or hospital receives it.
- Per-browser request history and cancellation. Requests remain **Requested · Demo only** until cancelled. There is no admin interface, approval workflow, admin credential, payment or real booking integration.

## Model labels: verify before using predictions

Your trained model folder is not present in this package. It contains only the original installation placeholder. The supplied catalogue was seeded from the mapping you pasted, recorded separately in `backend/data/provided_model_labels.json`; that file is **not** a classifier configuration or a substitute for trained weights.

When the actual `backend/models/speciality_biomedbert/config.json` exists, the catalogue loader uses its labels and refuses a CSV whose specialties do not match. The seeding script always prefers the real model config. No model labels are manually reordered or invented in prediction code.

Install your **entire** original export, then reseed. If the actual model has 14 labels instead, this generates at least 70 profiles using those actual labels. A 15-label config cannot be paired with 14-output tensors; the model inspector will reject that mismatch.

## Local installation

Use [CPU_SETUP.md](CPU_SETUP.md) for direct Windows Python installation and the larger `/symptoms` page. No Docker, WSL or IndicTransToolkit is required. Keep your trained model folder, private `.env` and populated appointment CSV when merging this project.

Run these in the VS Code terminal from `care-route`:

```powershell
.\setup_windows.bat
.\start_windows.bat
```

M2M100 (`facebook/m2m100_418M`) is the public CPU Bangla text translator. Voice uses Whisper medium INT8 CPU to translate Bangla audio directly into editable English, bypassing M2M100. No Hugging Face model-access approval is required for the default translator.

The included doctor CSV is provisionally seeded from your supplied mapping. To reseed from your actual model config, stop the running server, run the following, then restart:

```powershell
.\.venv\Scripts\python.exe scripts/seed_demo_doctors.py --force
.\start_windows.bat
```

Use `--model-dir` / `--output-dir` for custom model/data paths. The seeder changes fictional profiles, never model weights or appointment rows. Open http://127.0.0.1:8000/symptoms for the large form; independent care discovery is also on the landing page.

## Google Maps setup

1. Create or select a project in [Google Cloud Console](https://console.cloud.google.com/). Enable billing and both **Places API (New)** and **Maps JavaScript API**.
2. Create a **server key** for Places API (New). Restrict its allowed API to Places API (New); add a server IP restriction for a stable deployed backend. Put it in `GOOGLE_PLACES_API_KEY`. This key never leaves the backend.
3. Create a separate **browser key**, restricted to Maps JavaScript API and your website HTTP referrers. For local development add `http://127.0.0.1:8000/*` and `http://localhost:8000/*`. Add your HTTPS domain for deployment. Put it in `GOOGLE_MAPS_BROWSER_KEY`. Browser map keys are public by design and require restrictions.
4. For deployment create a JavaScript map ID and set `GOOGLE_MAPS_MAP_ID`. `DEMO_MAP_ID` is only Google's local testing map ID, not fictional hospital data.
5. Set budget alerts and request quotas in Google Cloud before a public demonstration. Ratings/contact fields requested here affect billing. This app does not enable billing or create cloud resources for you.
6. Restart the backend and test the hospital search. Maps and Places can fail independently: results can still display in a list if the map key fails, and demo requests work without either Google key. No hospitals are fabricated when a key is missing.

`.env` additions:

```dotenv
GOOGLE_PLACES_API_KEY=your_server_places_key
GOOGLE_MAPS_BROWSER_KEY=your_restricted_browser_key
GOOGLE_MAPS_MAP_ID=DEMO_MAP_ID
# Optional, absolute and persistent; defaults to backend/data.
# DATA_DIR=/absolute/path/to/data
COOKIE_SECURE=0
```

Use `COOKIE_SECURE=1` under HTTPS. Never commit `.env`, keys or patient CSVs. Do not put the Places server key into the frontend or the browser key field. No Geocoding, Directions or Routes API is needed: manual locations use Places Text Search; directions open Google Maps links.

References: [Nearby Search (New)](https://developers.google.com/maps/documentation/places/web-service/nearby-search), [place types](https://developers.google.com/maps/documentation/places/web-service/place-types), [map loader](https://developers.google.com/maps/documentation/javascript/load-maps-js-api), [API key restrictions](https://developers.google.com/maps/api-security-best-practices).

## How to test

1. **Existing AI:** install the matching trained export, start with `LOAD_MODELS=1`, and verify `/api/health`. Open `/symptoms` and test English symptoms, typed Bangla translation and microphone speech translated directly into English; confirm editable English and three genuine model-ranked results. The highest specialty becomes the default for doctor exploration.
2. **Real hospitals:** choose Option A, grant location permission or search `Dhanmondi, Dhaka`, select a returned location, then try all four radiuses. Check actual Google names/addresses, optional ratings/contact, separate details, pins and directions. Deny location to verify manual search still works. This lists nearby facilities; it does not verify their ability to treat the predicted specialty.
3. **Demo doctors:** choose Option B, select a specialty, confirm five fictional profiles with Dhaka addresses and no adjacent map. Check that detail text is readable on desktop and mobile. Inspect a profile and choose a date/time. All times are **Asia/Dhaka (UTC+06:00)**. Dates begin tomorrow and extend 14 days.
4. **CSV booking:** use fictional patient details and a Bangladesh-format mobile number, acknowledge the notice, and submit. Check **Requested · Demo only**, open My demo requests, reload, and refresh status. Check the row in `backend/data/demo_appointments.csv` (or your `DATA_DIR`). Name/phone are not sent to Google.
5. **Double booking:** another browser/private session cannot request the same doctor/time. The server returns HTTP 409 even for concurrent requests. Cancelling your own request frees the slot. Requests from other browser sessions are not visible and cannot be cancelled by ID alone.
6. **Failure states:** remove each Google key separately, test an unsupported radius through the API, try an invalid phone and a past/non-offered slot. No fake real-hospital results or fake model predictions should appear.

Automated backend checks:

```bash
python -m unittest discover -s tests -v
node --check frontend/app.js
node --check frontend/discovery.js
```

Optional repeatable frontend logic integration test (Node.js 18+; npm is not needed to run the website):

```bash
npm ci
npm run test:dom
```

This uses a DOM emulator and the actual FastAPI application with an isolated temporary CSV, not a rendered browser. It exercises catalogue selection, profile and slot controls, booking submission, per-browser history, cancellation and missing-key errors. It creates no simulated model predictions or production hospital results. Set the `PYTHON` environment variable if your virtual environment's Python executable has a different name/path.

The Google HTTP contract test uses clearly labelled test fixtures through an injected test transport; production always calls Google. Automated checks do not certify live credentials, real map rendering, model quality or medical suitability.

## Endpoints

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/public-config` | Restricted browser map key + setup status; never the server key |
| GET | `/api/places/locations?q=...` | Real manual location search |
| GET | `/api/places/nearby?latitude=...&longitude=...&radius_km=5` | Real nearby hospitals/clinics |
| GET | `/api/places/{place_id}` | Actual Google place details |
| GET | `/api/demo/doctors?specialty=...` | CSV profiles matched to a saved specialty |
| GET | `/api/demo/doctors/{doctor_id}` | Fictional profile |
| GET | `/api/demo/doctors/{doctor_id}/availability` | Offered and unavailable demo slots |
| POST | `/api/demo/appointments` | Save one acknowledged demo request |
| GET | `/api/demo/appointments/my` | This browser's request status |
| POST | `/api/demo/appointments/{appointment_id}/cancel` | Cancel this browser's request |

Existing `/api/predict`, `/api/translate`, `/api/transcribe` and `/api/health` routes remain. `/api/transcribe` returns English from Whisper's direct speech-translation task; see CPU_SETUP.md for its new contract. `/api/docs` is not the docs route; FastAPI's interactive docs are at `/docs`. There are no admin routes or credentials.

## Persistence and limits

`demo_appointments.csv` is a real private server-side CSV, created with a header if absent. Writes hold a cross-process file lock, check for an occupied doctor/slot, then atomically replace the CSV. Pending requests reserve a slot. This prevents double booking for processes sharing the **same local data directory**.

Run this demonstration on one host with persistent local disk. Do not put the CSV on a shared network/Drive-sync filesystem or run independently replicated backends against different copies. For multi-host production use a database with a unique doctor/slot constraint. This project intentionally keeps the CSV workflow requested for the hackathon.

An HTTP-only, SameSite browser cookie identifies demo history; the CSV stores a hash, not the session token. This is not a patient account system or identity verification. Clearing cookies or switching browsers loses access to that session's history. Appointment CSVs contain name and phone: use fictional inputs, keep the file private, and delete demo rows when finished. The release archive contains an empty appointment CSV, not test patient records.

The **LIVE APPOINTMENT** design label refers to an interactive demonstration. It does not indicate a real hospital connection. Model output remains experimental specialty guidance rather than diagnosis or emergency triage.

## Created and modified files

Created: `backend/app/labels.py`, `backend/app/discovery_api.py`, `backend/app/services/places.py`, `backend/app/services/demo_doctors.py`, `backend/app/services/appointments.py`, `backend/data/provided_model_labels.json`, `backend/data/demo_seed_metadata.json`, `backend/data/demo_doctors.csv`, `backend/data/demo_appointments.csv`, `scripts/seed_demo_doctors.py`, `frontend/discovery.js`, `frontend/discovery.css`, `frontend/legal.html`, `tests/test_discovery.py`, `tests/test_discovery_dom.cjs`, `tests/dom_bridge.py`, `package-lock.json`, this setup guide.

Modified: `backend/app/config.py`, `backend/app/main.py`, `backend/app/inspect_model.py`, `backend/app/services/classifier.py`, `backend/requirements.txt`, `frontend/index.html`, `frontend/app.js`, `package.json`, `.env.example`, `.gitignore`, `README.md`, `VERIFICATION.md`. The current native CPU revision uses M2M100 for typed text and direct Whisper English speech translation as documented in CPU_SETUP.md. Trained classifier weights remain unchanged.

## Demo hospitals without Google (PLACES_DEMO)

For demos without Google keys, set `PLACES_DEMO=1` (the default in `.env.example`). "Hospitals near me" then uses about 30 **fictional** Dhaka hospitals from `backend/data/demo_hospitals.csv` and areas from `backend/data/demo_areas.csv`, shown on a free OpenStreetMap (Leaflet 1.9.4, no key). Every name is marked "(Demo)", there are no phone numbers (Call shows a note instead of dialling), and Directions opens a normal Google Maps link to the coordinates. As soon as `GOOGLE_PLACES_API_KEY` is set, real Google results are used instead; demo and real data are never mixed.
