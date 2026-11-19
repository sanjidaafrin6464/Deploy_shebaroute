# Changes made for this deployment package

The uploaded CareRoute.zip is the source of this package. Original styling,
pages, CSV doctor catalogue, urgent-symptom rules, explanations, translation
logic, microphone controls and optional partner inbox are preserved.

Added:
- hf-space/: deployable inference-only Gradio / ZeroGPU service, with the current
  classifier, translation/readback, speech, explanation, safety and vocabulary code.
- index.py, vercel.json, pyproject.toml, root requirements.txt, .vercelignore and
  scripts/build_public.py: lightweight FastAPI + static website deployment.
- backend/app/services/remote_models.py: current website API → named Space APIs.
- backend/app/services/hub_appointments.py: private CSV storage with optimistic
  commit concurrency; no persistent local-disk claim on Vercel.
- scripts/sync_hosted_catalogue.py: optional doctor CSV reseed from loaded model labels.
- START_DEPLOYMENT.md and tests/test_hosted_deployment.py.

Modified:
- backend/app/config.py: hosted settings while retaining local CPU defaults.
- backend/app/main.py: select hosted adapter and support speech submit/poll.
- backend/app/discovery_api.py and services/demo_doctors.py: private CSV store in
  hosted mode and verify catalogue specialties against the loaded model mapping.
- frontend/app.js: handle long CPU speech using 202/job polling; preserve review,
  cancellation and prediction flows; allow longer hosted readback requests.
- services/registry.py: when all local services are disabled, avoid requiring
  Torch just to report them disabled (found by the existing tests).
- .env.example / .gitignore / package.json and the microphone DOM test: hosting
  configuration and explicit async-transport regression check.

Not changed: trained weights, classifier preprocessing/tokenization, model label
mapping, translation generation settings, current frontend design or map source.
No model weights or fabricated inference fallback are included.
