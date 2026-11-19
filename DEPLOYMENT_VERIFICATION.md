# Deployment checks

Completed against the updated uploaded project:

- 71 Python unit/API tests passed: existing app, translation/voice contracts,
  English guard, safety rules, word explanations, discovery, CSV appointments,
  partner inbox, plus the new hosted adapters and persistence boundary tests.
- Four DOM checks passed: symptoms discovery, landing discovery, original voice
  review protocol and the new hosted voice submit/poll/review protocol.
- Built the actual Gradio 6.16.0 diagnostic UI with model/hardware imports isolated;
  checked seven named APIs, parameter schema, microphone-only input and explicit
  unavailable responses. No synthetic predictions were used by the delivered app.
- Imported the Vercel entrypoint without Torch and checked pages, assets, public
  configuration and the preserved OpenStreetMap demo-location endpoint.
- Checked Python/JavaScript syntax, generated static assets and preserved copies
  of current classifier, text/speech translation, safety, explanation, text cleaner
  and symptom vocabulary code.
- Verified a stale parent commit is rejected and public appointment storage is
  refused using explicit repository test fixtures, without external writes.

Not completed:

- Live Hugging Face deployment and loading/inference with your private trained
  weights. The ZIP contains no model weights; you must upload the Space code.
- Real translation quality, microphone recognition quality or clinical accuracy.
- Live Vercel deployment, Google Places calls, private dataset persistence or
  cross-instance concurrency against your actual accounts.
- Visual browser rendering (DOM checks are not screenshot comparisons).

Complete START_DEPLOYMENT.md tests after deploying. Model-service failures are
reported honestly; production code contains no mock predictions or translations.
