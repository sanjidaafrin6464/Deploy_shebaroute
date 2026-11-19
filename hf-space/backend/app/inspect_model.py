"""Inspect the actual exported files. Never downloads or initializes a new head."""
import argparse
import hashlib
import json
import re
import struct
from pathlib import Path
from .labels import labels_from_config


def inspect_model(path: Path, hash_weights: bool = False) -> dict:
    path = Path(path)
    required = ("config.json", "model.safetensors", "tokenizer_config.json")
    missing = [name for name in required if not (path / name).is_file()]
    if missing:
        raise ValueError("Missing exported model files: " + ", ".join(missing))
    if not any((path / name).is_file() for name in ("tokenizer.json", "vocab.txt")):
        raise ValueError("The matching exported tokenizer vocabulary is missing.")
    config = json.loads((path / "config.json").read_text(encoding="utf-8"))
    mapping = labels_from_config(path / "config.json")
    class_count = len(mapping)
    if config.get("model_type") != "bert":
        raise ValueError("Expected your exported BERT classifier.")
    weights = path / "model.safetensors"
    with weights.open("rb") as stream:
        first = stream.read(8)
        if len(first) != 8:
            raise ValueError("The weight file is empty or incomplete.")
        size = struct.unpack("<Q", first)[0]
        if size > 10 * 1024 * 1024:
            raise ValueError("Invalid safetensors header.")
        header = json.loads(stream.read(size))
    shape = header.get("classifier.weight", {}).get("shape")
    bias = header.get("classifier.bias", {}).get("shape")
    if shape != [class_count, config.get("hidden_size")] or bias != [class_count]:
        raise ValueError("Fine-tuned classification-head tensors are absent or incompatible. Do not use the original masked-language-model weights.")
    data_bytes = weights.stat().st_size - 8 - size
    offsets = [v.get("data_offsets", [0, 0])[1] for k, v in header.items() if k != "__metadata__"]
    if not offsets or max(offsets) != data_bytes:
        raise ValueError("The safetensors file appears truncated or malformed.")
    result = {"model_directory": str(path.resolve()), "model_type": config["model_type"], "class_count": class_count,
              "id2label": mapping, "classifier_shape": shape, "weight_bytes": weights.stat().st_size}
    if hash_weights:
        digest = hashlib.sha256()
        with weights.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        result["weights_sha256"] = digest.hexdigest()
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    parser.add_argument("--sha256", action="store_true")
    args = parser.parse_args()
    print(json.dumps(inspect_model(args.path, args.sha256), ensure_ascii=False, indent=2))
