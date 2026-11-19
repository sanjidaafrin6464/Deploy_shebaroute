# Direct Bangla voice translation verification

## Completed

- 21 backend tests pass: existing validation, audio cleanup, CPU settings, direct voice translation separated from typed-text translation, source-number/negation preservation, uncertain-clause rejection, demo catalogue/labels, CSV booking persistence/privacy/cancellation, concurrent double-booking prevention, Google HTTP contracts, native M2M100 loader contract and environment migration.
- Native translation contract verifies CPU loading, Bangla source code, forced English target token, deterministic decoding, public download without an HF token and weights-only checkpoint loading. Fixture outputs are restricted to tests and never act as production translations or predictions.
- Environment migration is idempotent and preserves existing keys and LOAD_MODELS preferences. The default/legacy translation settings select M2M100 without IndicTransToolkit.
- A dedicated voice DOM test uses labelled protocol fixtures to exercise microphone controls, direct English preview while the text translator is unavailable, no text-translation request, mandatory confirmation and confirmation reset after editing. It does not measure actual audio accuracy.
- Both pages pass DOM-emulator integration against the actual FastAPI TestClient and temporary CSV storage: input controls, no file upload, profile/slot selection, request creation/history/cancellation and honest missing-key states. No invented specialty predictions are supplied.
- This revision enlarges detail text, removes the demo-doctor map/sidebar and regenerates 75 fictional Bangladeshi-style profiles with Dhaka chamber addresses. DOM checks verify detail font sizes, the absence of the sidebar, and that doctor browsing does not load the Google Maps script. The real-hospital map remains.
- This revision changes the speech service, voice response contract, model-health voice metadata and symptom-page recording/review flow. The trained classifier loader, typed-text translator, Google Places service, appointment service, runtime dependencies and environment settings remain byte-identical to the preceding Dhaka frontend release. Doctor IDs remain stable, preserving existing CSV booking relationships. Existing saved appointment descriptions are not rewritten.
- Dockerfile, Compose configuration and Docker ignore file are removed. No dependency on IndicTransToolkit remains.
- The shipped appointment CSV contains only its header. No private .env, tokens, trained model tensors, test patient records or cached models are distributed.

## Practical limits

- The workspace is Linux, so Windows batch execution and native Windows installation were not executed here. The scripts use standard cmd/Python commands and the translator uses built-in Transformers classes rather than Linux-only toolkit code. Test the complete install on your own Windows machine.
- Actual M2M100 inference/quality was not benchmarked here; the real checkpoint is approximately 1.94 GB and requires full runtime/downloads. check_cpu_translation.py runs actual inference after installation, with no fallback output. This is a portability change, not proof of greater medical accuracy, speed or reduced memory.
- Direct Whisper translation was not run with actual weights/audio here. The reported ear-pain example has not been audio-benchmarked; no accuracy improvement is claimed.
- Original BiomedBERT tensors, microphone hardware and real speech quality remain unverified because the original model/runtime assets were unavailable in this workspace.
- Real Google API calls, map rendering, key restrictions and billing require your credentials. Tests only verify request/response contracts and error states.
- Visual desktop/mobile rendering was not verified by a real browser; DOM behavior and responsive source are checked.

The demo catalogue uses the user's supplied 15-label mapping until the actual model config is installed. Startup validates labels against that config and rejects a mismatch; reseed from it before the live hackathon demonstration. Predictions and translations remain experimental and require human review.
