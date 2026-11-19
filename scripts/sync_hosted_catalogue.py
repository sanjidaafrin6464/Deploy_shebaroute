"""Only if labels changed: rebuild fictional doctors from the loaded Space config.

Install root requirements, then run from the project root:
  python scripts/sync_hosted_catalogue.py

Never changes weights or appointment CSVs. Review/redeploy the generated catalogue.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    from gradio_client import Client
    from backend.app.labels import labels_from_config
    from scripts.seed_demo_doctors import generate
    client = Client(os.getenv("HF_SPACE_ID", "Sanjida6464/shebaroute-model-api"),
                    hf_token=os.getenv("HF_API_TOKEN") or False, verbose=False)
    health = client.predict(api_name="/health")
    if health.get("models", {}).get("classifier", {}).get("status") != "ready":
        raise SystemExit("The actual trained classifier must be ready before generating doctors.")
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "config.json"
        path.write_text(json.dumps({"id2label": health.get("id2label", {})}), encoding="utf-8")
        labels_from_config(path)
        generate(path, ROOT / "backend/data", 5, True, provided=False)
        (ROOT / "backend/data/provided_model_labels.json").write_text(json.dumps({
            "source": "Actual loaded HF Space model config; verified at generation time.",
            "id2label": health["id2label"]}, indent=2), encoding="utf-8")
    print("Review the new demo CSV, then redeploy Vercel. Existing appointment CSVs were not edited.")


if __name__ == "__main__":
    main()
