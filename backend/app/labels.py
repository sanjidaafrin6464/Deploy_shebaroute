"""Read label metadata without importing torch or changing trained weights."""
import json
import re
from pathlib import Path


def labels_from_config(path: Path) -> dict[int, str]:
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    mapping = config.get("id2label", {})
    if not isinstance(mapping, dict) or len(mapping) < 3:
        raise ValueError("config.json must contain at least three saved specialty labels.")
    if set(mapping) != {str(i) for i in range(len(mapping))}:
        raise ValueError("Saved id2label keys must be consecutive numeric IDs starting at zero.")
    result = {i: mapping[str(i)] for i in range(len(mapping))}
    labels = list(result.values())
    if any(not isinstance(s, str) or not s.strip() or re.fullmatch(r"LABEL_\d+", s) for s in labels):
        raise ValueError("Saved specialty labels must be meaningful strings.")
    if len(set(labels)) != len(labels):
        raise ValueError("Saved specialty labels must be unique.")
    return result


# What patients see. The trained model's own label stays unchanged inside the model and
# the urgent-symptom rules; it is renamed only where results leave the backend.
PUBLIC_NAMES = {"Emergency Medicine": "General Medicine"}
_REASONS = {"The model ranked Emergency Medicine first for this description.":
            "The model rated this description as possibly urgent."}


def public_label(name):
    """Patient-facing name for a model label; also accepts the old name from older pages."""
    return PUBLIC_NAMES.get(name, name) if isinstance(name, str) else name


def public_labels(mapping: dict) -> dict:
    return {key: public_label(value) for key, value in mapping.items()}


def _rename(value):
    if isinstance(value, str):
        return _REASONS.get(value, public_label(value))
    if isinstance(value, list):
        return [_rename(item) for item in value]
    if isinstance(value, dict):
        return {public_label(key): _rename(item) for key, item in value.items()}
    return value


def public_prediction(result: dict) -> dict:
    """Rename labels in a prediction (local model or Hugging Face Space alike).

    The model's emergency class is shown as General Medicine. When it is the only
    suggestion, it becomes the suggested card (it was hidden before, as Emergency
    Medicine was never offered for booking), carrying the score shown as the
    emergency signal, so that number is not shown twice."""
    out = _rename(result)
    general = PUBLIC_NAMES["Emergency Medicine"]
    rows = out.get("display_scores")
    if (out.get("primary_specialty") == general and isinstance(rows, list)
            and not any(row.get("recommended") for row in rows) and isinstance(out.get("emergency_signal"), (int, float))):
        out["display_scores"] = [{"specialty": general, "score": float(out["emergency_signal"]),
                                  "recommended": True, "source": "model"}] + rows[:2]
        out["emergency_signal"] = None
    return out
