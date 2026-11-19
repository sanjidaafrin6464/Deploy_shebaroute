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
