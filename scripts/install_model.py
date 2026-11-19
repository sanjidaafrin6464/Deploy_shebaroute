"""Copy the user's existing exported folder/ZIP without changing any weights."""
import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.inspect_model import inspect_model


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Downloaded exported folder or ZIP from your Google Drive")
    parser.add_argument("--replace", action="store_true", help="Replace a previously installed local model")
    args = parser.parse_args()
    destination = ROOT / "backend/models/speciality_biomedbert"
    with tempfile.TemporaryDirectory() as temporary:
        source = args.source.expanduser().resolve()
        if source.is_file() and zipfile.is_zipfile(source):
            extracted = Path(temporary) / "export"
            extracted.mkdir()
            with zipfile.ZipFile(source) as archive:
                if sum(item.file_size for item in archive.infolist()) > 12 * 1024 ** 3:
                    raise ValueError("Archive is too large. Export only the trained model folder.")
                for item in archive.infolist():
                    path = extracted / item.filename
                    if not path.resolve().is_relative_to(extracted.resolve()) or (item.external_attr >> 16) & 0o170000 == 0o120000:
                        raise ValueError("Unsafe archive path or symbolic link.")
                archive.extractall(extracted)
            candidates = [p.parent for p in extracted.rglob("config.json") if p.parent.name == "speciality_biomedbert"]
            if not candidates and (extracted / "config.json").is_file():
                candidates = [extracted]
            if len(candidates) != 1:
                raise ValueError("ZIP must contain exactly one speciality_biomedbert folder. Download that specific folder from Drive.")
            source = candidates[0]
        if not source.is_dir():
            raise ValueError("Source must be the exported model folder or its ZIP.")
        inspected = inspect_model(source, hash_weights=True)
        if source == destination.resolve():
            print(json.dumps(inspected, indent=2)); return
        if (destination / "model.safetensors").exists() and not args.replace:
            raise ValueError("A local model already exists. Use --replace to explicitly replace it.")
        allowed = {"config.json", "model.safetensors", "tokenizer_config.json", "tokenizer.json", "vocab.txt", "special_tokens_map.json", "added_tokens.json"}
        destination.parent.mkdir(parents=True, exist_ok=True)
        # Stage and validate a complete copy before touching any existing model.
        with tempfile.TemporaryDirectory(dir=destination.parent) as stage_name:
            stage = Path(stage_name)
            copied = {}
            for path in source.iterdir():
                if path.is_file() and path.name in allowed:
                    shutil.copy2(path, stage / path.name)
                    if digest(path) != digest(stage / path.name):
                        raise IOError(f"Copy verification failed: {path.name}")
                    copied[path.name] = digest(path)
            inspect_model(stage)
            (stage / "export_sha256.json").write_text(json.dumps(copied, indent=2))
            if destination.exists():
                backup = destination.with_name(destination.name + ".backup-" + datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f"))
                destination.rename(backup)
                print("Previous directory preserved at:", backup)
            shutil.copytree(stage, destination)
        print("Original trained files installed and SHA-256 verified:", destination)
        print(json.dumps(inspected, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
