"""Continue fine-tuning the specialty model on extra examples (runs on a Mac GPU, CUDA or CPU).

The data mixes new examples for weak specialties with "replay" examples for every
other specialty, so the model learns the new cases without forgetting the rest.
Labels are never changed: the model keeps its original 14 specialties.

Usage:
  python scripts/finetune.py
  python scripts/finetune.py --base backend/models/speciality_biomedbert_v2 --data training/combined_train.csv \
      --output backend/models/speciality_biomedbert_v5 --epochs 3 --class-weights balanced
  python scripts/finetune.py --base backend/models/speciality_biomedbert --output backend/models/speciality_biomedbert_v3
"""
import argparse
import csv
import json
import random
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import torch  # noqa: E402
from transformers import AutoModelForSequenceClassification, AutoTokenizer  # noqa: E402

from backend.app.inspect_model import inspect_model  # noqa: E402
from backend.app.text import clean_text  # noqa: E402


def pick_device(requested: str) -> torch.device:
    if requested != "auto":
        return torch.device(requested)
    if torch.cuda.is_available():
        return torch.device("cuda")
    if torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", type=Path, default=ROOT / "backend/models/speciality_biomedbert")
    parser.add_argument("--data", type=Path, default=ROOT / "training/finetune_data.csv")
    parser.add_argument("--test-set", type=Path, action="append",
                        help="Sentences that must not be in the training data (repeatable; "
                             "default: evaluation/test_set.csv and evaluation/real_holdout.csv)")
    parser.add_argument("--output", type=Path, default=ROOT / "backend/models/speciality_biomedbert_v3")
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--lr", type=float, default=2e-5)
    parser.add_argument("--max-length", type=int, default=64, help="Token limit per sentence (longer ones are cut)")
    parser.add_argument("--class-weights", choices=["none", "balanced"], default="balanced",
                        help="balanced: weight each specialty by n / (14 * its count), so rare ones count as much")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--device", default="auto", help="auto, mps, cuda or cpu")
    args = parser.parse_args()

    random.seed(args.seed)
    torch.manual_seed(args.seed)
    if args.output.resolve() == args.base.resolve():
        parser.error("--output must be a new folder; the base model is never overwritten.")
    if args.output.exists():
        parser.error(f"{args.output} already exists. Remove it or choose another --output.")

    tokenizer = AutoTokenizer.from_pretrained(str(args.base), local_files_only=True)
    model = AutoModelForSequenceClassification.from_pretrained(str(args.base), local_files_only=True, use_safetensors=True)
    label2id = {label: int(index) for index, label in model.config.id2label.items()}

    with args.data.open(encoding="utf-8", newline="") as stream:
        rows = [(clean_text(row["text"]), row["label"]) for row in csv.DictReader(stream)]
    unknown = sorted({label for _, label in rows if label not in label2id})
    if unknown:
        raise SystemExit(f"Labels not in the model: {unknown}. The model's labels are: {sorted(label2id)}")
    test_sets = args.test_set or [p for p in (ROOT / "evaluation/test_set.csv", ROOT / "evaluation/real_holdout.csv") if p.is_file()]
    for test_set in test_sets:
        with test_set.open(encoding="utf-8", newline="") as stream:
            test_texts = {" ".join(row["text"].split()).lower() for row in csv.DictReader(stream)}
        leaked = [text for text, _ in rows if " ".join(text.split()).lower() in test_texts]
        if leaked:
            raise SystemExit(f"{len(leaked)} training sentences are in {test_set.name}: {leaked[:3]}")

    device = pick_device(args.device)
    counts = Counter(label for _, label in rows)
    weights = [len(rows) / (len(label2id) * counts[label]) if counts[label] else 0.0
               for label, _ in sorted(label2id.items(), key=lambda item: item[1])]
    if args.class_weights == "none":
        weights = [1.0] * len(label2id)
    loss_fn = torch.nn.CrossEntropyLoss(weight=torch.tensor(weights, dtype=torch.float32, device=device))
    print("Examples and class weight per specialty:")
    for label, index in sorted(label2id.items(), key=lambda item: item[1]):
        print(f"  {label:20} {counts[label]:>6}  {weights[index]:.2f}")
    model.to(device).train()
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.01)
    steps_per_epoch = (len(rows) + args.batch_size - 1) // args.batch_size
    total_steps = steps_per_epoch * args.epochs
    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lambda step: max(0.0, 1 - step / total_steps))
    print(f"Training on {device}: {len(rows)} examples, {args.epochs} epochs, {total_steps} steps")

    started = time.time()
    for epoch in range(args.epochs):
        random.shuffle(rows)
        total_loss = 0.0
        for start in range(0, len(rows), args.batch_size):
            batch = rows[start:start + args.batch_size]
            inputs = tokenizer([text for text, _ in batch], return_tensors="pt", truncation=True,
                               max_length=args.max_length, padding=True).to(device)
            labels = torch.tensor([label2id[label] for _, label in batch], device=device)
            loss = loss_fn(model(**inputs).logits, labels)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            scheduler.step()
            optimizer.zero_grad()
            total_loss += loss.item() * len(batch)
            step = start // args.batch_size + 1
            if step % 100 == 0:
                print(f"    step {step}/{steps_per_epoch}  loss {total_loss / (start + len(batch)):.4f}  "
                      f"({time.time() - started:.0f}s)", flush=True)
        print(f"  epoch {epoch + 1}/{args.epochs}  loss {total_loss / len(rows):.4f}  ({time.time() - started:.0f}s)")

    model.to("cpu").eval()
    args.output.mkdir(parents=True)
    model.save_pretrained(str(args.output), safe_serialization=True)
    tokenizer.save_pretrained(str(args.output))
    (args.output / "training_info.json").write_text(json.dumps({
        "base_model": str(args.base.resolve().name), "data": str(args.data.relative_to(ROOT)), "examples": len(rows),
        "epochs": args.epochs, "batch_size": args.batch_size, "learning_rate": args.lr, "max_length": args.max_length,
        "seed": args.seed, "class_weights": args.class_weights, "label_counts": dict(counts), "device": str(device), "seconds": round(time.time() - started),
    }, indent=2) + "\n", encoding="utf-8")
    inspect_model(args.output)  # same file checks the app runs at startup
    print(f"Saved and validated: {args.output}")


if __name__ == "__main__":
    main()
