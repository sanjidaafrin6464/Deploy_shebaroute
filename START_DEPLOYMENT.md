# Deploy your UPDATED ShebaRoute project

This package was built from the CareRoute.zip you just uploaded. Do not use the
earlier standalone HF package. Your trained model repository, Space and secrets
already created on Hugging Face can be reused.

## A. Finish Hugging Face now

1. Extract this ZIP. Open **CareRoute → hf-space** on your PC.
2. Open https://huggingface.co/spaces/Sanjida6464/shebaroute-model-api/tree/main.
3. Choose **Contribute → Upload files**. Drag these items from INSIDE hf-space:

   | Files | Folder |
   | --- | --- |
   | app.py, jobs.py, README.md, requirements.txt, packages.txt | Entire backend folder |

4. Keep the `backend/app/services` and `backend/data` folder hierarchy. `app.py`
   must appear at the Space root; do not upload a ZIP or an enclosing hf-space folder.
5. Replace the Blank template README.md with the supplied README.md. Commit.
6. Confirm hardware **ZeroGPU / Free**. Keep these existing settings:

   | Kind | Name | Value |
   | --- | --- | --- |
   | Variable | MODEL_REPO_ID | Sanjida6464/speciality_biomedbert |
   | Secret | MODEL_TOKEN | Read token for that private model repository |

7. Wait for Building → Running. The initial model downloads can take several
   minutes. Open the Space App. The classifier, speech and text_translation
   services should all say `ready`.
8. Test an English sentence, tick review and click Find Doctor Specialty. Confirm
   actual top-three predictions, the word explanation and saved specialty labels.
9. Test Bangla text, then a 5–15 second microphone recording. Review/edit English
   before predicting. Also test **Read this back in Bangla**.

The service preserves your UPDATED short-English guard, symptom vocabulary,
word-removal explanations, urgent-rule output and Bangla readback. The unchanged
trained weights are loaded from your model repo; they are not in this ZIP.

The diagnostic Gradio page is not your website frontend. Your current styled
website, discovery and partner pages are preserved for Vercel below.

If an individual service fails, its state is `error`, never a fake prediction.
Check model files, token permissions and logs, fix the issue and restart.
Missing MODEL_REPO_ID or incomplete export: check your trained model repository
root contains config.json, model.safetensors and matching tokenizer files.
Share build/runtime error text without tokens if you need help.

## B. Prepare durable appointment CSV storage (before testing bookings)

Vercel's local filesystem cannot reliably persist shared CSV bookings. This
package keeps CSV format by storing one CSV in a separate PRIVATE HF dataset
repository. It does not put bookings in the public model Space.

1. Open https://huggingface.co/new-dataset.
2. Owner Sanjida6464; name **shebaroute-demo-appointments**; select **Private**.
3. Create the repository. An empty initialized repo is sufficient; the app creates
   demo_appointments.csv on the first booking. Do not upload the doctor CSV there.
4. At https://huggingface.co/settings/tokens, create a separate fine-grained token
   with **write access** only to that appointment dataset repository.
5. Save it as APPOINTMENTS_HF_TOKEN in Vercel in step C. Keep MODEL_TOKEN read-only
   in the model Space; it does not need changing.

Every mutation uses a parent-commit check. If another instance changed the CSV,
the save fails with a conflict rather than overwriting it. The patient refreshes
slots and retries. This is suitable for a small hackathon demo, not a production
booking database. The repo must stay private. Use fictional patient/contact data;
CSV commit history retains earlier versions, including deleted/changed entries.

## C. Deploy frontend + thin backend on Vercel

Do this only after A works. No ML model, Torch or Whisper is installed on Vercel.

1. Put the contents of this **CareRoute** folder into your GitHub project repo.
   Do not upload .env, model weights, .venv or node_modules. Keep hf-space in the
   source repo if desired; .vercelignore excludes it from the Vercel upload.
2. Open https://vercel.com/new and import that GitHub repository.
3. Root Directory: the folder containing **index.py, pyproject.toml and vercel.json**.
   If your repo has an outer CareRoute folder, set Root Directory to CareRoute.
4. Framework preset: **FastAPI**. Keep the configured build command
   `python scripts/build_public.py`. Do not set a separate Output Directory.
5. Add these Vercel environment variables for Production (and Preview if testing):

   | Name | Value |
   | --- | --- |
   | MODEL_PROVIDER | hf |
   | HF_SPACE_ID | Sanjida6464/shebaroute-model-api |
   | COOKIE_SECURE | 1 |
   | PLACES_DEMO | 1 |
   | APPOINTMENTS_DATASET_ID | Sanjida6464/shebaroute-demo-appointments |
   | APPOINTMENTS_HF_TOKEN | Secret write token from B |
   | HF_API_TOKEN | Optional HF token for authenticated Space API access/quota |
   | PARTNER_ACCESS_CODE | Your own long random code, if using the existing partner inbox |

6. Click **Deploy**. No Docker or local GPU is required.
7. Open the assigned https://...vercel.app address. If you edit environment values
   later, redeploy for them to take effect.

HF_API_TOKEN is optional for public Spaces. Authenticated calls share that token
owner's GPU allowance; an account token does not provide unlimited inference.
Never use NEXT_PUBLIC_ or VITE_ prefixes for server secrets.

Your current free-map behavior is preserved: PLACES_DEMO=1 uses OpenStreetMap
with clearly fictional hospital data. It is not live hospital discovery. For
real Google results, add your existing server GOOGLE_PLACES_API_KEY and public
GOOGLE_MAPS_BROWSER_KEY plus map ID; Google billing restrictions still apply.
This package does not change the map provider or invent real hospital results.

## D. Test the full public site

1. Open /symptoms: /api/health should report your three remote services ready.
2. English: use an invented symptom sentence and predict. Confirm the updated
   word explanation and guidance still display.
3. Bangla text: translate, review English/Bangla readback, confirm, predict.
4. Bangla mic: allow microphone, record 5–15 seconds, translate, review, confirm.
   Vercel submits a background speech job and polls short requests until complete.
5. Browse model-matched doctors, view a profile and choose an offered slot.
   Submit a fictional patient name/phone with demo consent.
6. Reload / open My requests: the appointment must remain. Inspect the private
   dataset repo's CSV to confirm the row was saved.
7. In another browser try the same doctor and time: it must be unavailable or
   reject the request with 409. The other browser cannot see your requests.
8. Optional /partner: enter your own PARTNER_ACCESS_CODE and test confirm/decline.
   Your uploaded project already had this inbox; it is preserved, not newly added.

If doctors show **catalogue mismatch**, the CSV specialties differ from the actual
loaded model. Install root requirements and run `python scripts/sync_hosted_catalogue.py`,
then commit the regenerated doctor data and redeploy. This reads the real saved
Space label mapping and never edits trained weights or appointment CSVs.

## Local development stays available

Original setup_windows.bat / start_windows.bat use the original CPU implementation.
Use MODEL_PROVIDER=local and your local trained model export. The original full
ML requirements remain backend/requirements.txt; root requirements.txt is for
Vercel's lightweight API only. The model folder is not included in this ZIP.

To test only the hosted adapter locally instead:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:MODEL_PROVIDER="hf"
$env:HF_SPACE_ID="Sanjida6464/shebaroute-model-api"
$env:PLACES_DEMO="1"
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Use COOKIE_SECURE=0 for localhost HTTP. Booking needs the private dataset variables
even when using the hosted adapter locally. Never commit actual .env values.

## Practical free-tier limits

- Free ZeroGPU has daily quotas and queues; waking or rebuilding the Space can
  take time. A logged-in free account currently has 5 GPU minutes/day, anonymous
  usage 2 minutes/day. It is not an always-available service guarantee.
- Models cache for the lifetime of the running container. Replacement/rebuild can
  download them again; your uploaded model repository remains on the Hub.
- Hosted recording requests are limited to 4 MB to fit below Vercel's 4.5 MB
  request limit. Browser WebM/Opus clips are typically small; use short recordings.
- CPU speech results are held in Space memory for 30 minutes after completion.
  Restarted/expired jobs ask the user to record again. Vercel does not store audio.
- Text translation/readback requests are bounded below the 300-second Vercel
  function limit. Very long text/queues can still time out; use concise descriptions.
- Hugging Face CSV commits have API/storage limits. Keep demo traffic small;
  move bookings to a database for production.
- Real medical/speech accuracy cannot be verified from this ZIP without your
  private trained weights and live model downloads. Hosting does not fix accuracy.

Official references:
- https://huggingface.co/docs/hub/spaces-zerogpu
- https://huggingface.co/docs/hub/spaces-api-endpoints
- https://huggingface.co/docs/huggingface_hub/package_reference/hf_api#create_commit
- https://vercel.com/docs/frameworks/backend/fastapi
- https://vercel.com/docs/functions/limitations
