# Current deployment: Vercel + Hugging Face

Follow **[START_DEPLOYMENT.md](START_DEPLOYMENT.md)**.

- Upload only the contents of hf-space/ to the existing Gradio ZeroGPU Space.
- Keep your trained export in its separate model repository.
- Deploy this project root to Vercel for the styled frontend and thin FastAPI API.
- Store demo appointment CSVs in a separate private dataset repository.

The older CPU Docker Space instructions have been superseded. Docker files and
the old deploy script are retained for reference/local use; they are not used
by this free ZeroGPU + Vercel route. New CPU/Docker Space eligibility and pricing
differ from the old guide; do not follow that guide expecting free CPU hosting.
