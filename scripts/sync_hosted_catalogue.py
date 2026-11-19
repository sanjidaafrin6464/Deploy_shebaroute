"""Rebuild fictional doctors from the loaded Space's actual specialty labels.

Run only when the model's labels have changed:
    python scripts/sync_hosted_catalogue.py

Never changes trained weights or appointment CSVs.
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

    client = Client(
        os.getenv(
            "HF_SPACE_ID",
            "Sanjida6464/shebaroute-model-api",
        ),
        token=os.getenv("HF_API_TOKEN") or None,
        verbose=False,
    )

    health = client.predict(api_name="/health")

    classifier_status = (
        health.get("models", {})
        .get("classifier", {})
        .get("status")
    )

    if classifier_status != "ready":
        raise SystemExit(
            "The actual trained classifier must be ready "
            "before generating doctors."
        )

    with tempfile.TemporaryDirectory() as temp:
        config_path = Path(temp) / "config.json"

        config_path.write_text(
            json.dumps({
                "id2label": health.get("id2label", {}),
            }),
            encoding="utf-8",
        )

        labels_from_config(config_path)

        generate(
            config_path,
            ROOT / "backend/data",
            5,
            True,
            provided=False,
        )

        labels_path = ROOT / "backend/data/provided_model_labels.json"

        labels_path.write_text(
            json.dumps(
                {
                    "source": (
                        "Actual loaded HF Space model config; "
                        "verified at generation time."
                    ),
                    "id2label": health["id2label"],
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    print(
        "Review the new demo CSV, then redeploy Vercel. "
        "Existing appointment CSVs were not edited."
    )


if __name__ == "__main__":
    main()