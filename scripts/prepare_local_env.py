"""Create/migrate local defaults without printing private environment values."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL = "facebook/m2m100_418M"
LEGACY = {"ai4bharat/indictrans2-indic-en-dist-200M", "Helsinki-NLP/opus-mt-bn-en"}


def prepare(root=ROOT):
    root = Path(root)
    target = root / ".env"
    text = target.read_text(encoding="utf-8-sig") if target.exists() else (root / ".env.example").read_text(encoding="utf-8-sig")
    lines, present = [], set()
    for line in text.splitlines():
        match = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$", line)
        if match:
            key, raw = match.groups()
            present.add(key)
            value = raw.split(" #", 1)[0].strip().strip("\"'")
            if key == "TEXT_TRANSLATION_MODEL" and (value in LEGACY or not value):
                line = f"TEXT_TRANSLATION_MODEL={MODEL}"
        lines.append(line)
    for key, value in {"TEXT_TRANSLATION_MODEL": MODEL, "CPU_THREADS": "4", "LOAD_MODELS": "1"}.items():
        if key not in present:
            lines.append(f"{key}={value}")
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("Local .env is ready. Previous translator defaults were migrated; other settings and private keys were preserved.")


if __name__ == "__main__":
    prepare()
