"""Measure the specialty model on the held-out test set.

Runs the app's own SpecialtyClassifier (same text checks, model and urgent rules
as the live app) and reports two views:
  - model:        the model's own top-1 / top-3 answer
  - app (rules):  what the patient is actually told ("See X" or "See X or Y")

Usage:
  python scripts/evaluate_model.py
  python scripts/evaluate_model.py --model-dir backend/models/speciality_biomedbert_v2
  python scripts/evaluate_model.py --test-set evaluation/real_holdout.csv --training-set training/combined_train.csv \
      --output evaluation/results_v4_real_holdout.json
"""
import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.errors import ServiceError  # noqa: E402
from backend.app.services.classifier import SpecialtyClassifier  # noqa: E402


def load_rows(path: Path):
    with path.open(encoding="utf-8", newline="") as stream:
        return [(row["text"], row["label"]) for row in csv.DictReader(stream)]


def check_no_overlap(test_rows, training_csv: Path):
    if not training_csv.is_file():
        return
    training = {text.strip().lower() for text, _ in load_rows(training_csv)}
    leaked = [text for text, _ in test_rows if text.strip().lower() in training]
    if leaked:
        raise SystemExit(f"{len(leaked)} test sentences also appear in {training_csv}; the test would not be fair: {leaked[:3]}")


def per_class(pairs, labels):
    """pairs: (true, predicted) tuples. Returns precision/recall/F1 per label and macro-F1."""
    stats = {}
    for label in labels:
        tp = sum(t == label and p == label for t, p in pairs)
        fp = sum(t != label and p == label for t, p in pairs)
        fn = sum(t == label and p != label for t, p in pairs)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        stats[label] = {"precision": round(precision, 3), "recall": round(recall, 3), "f1": round(f1, 3), "support": tp + fn}
    macro = sum(s["f1"] for s in stats.values()) / len(stats)
    return stats, round(macro, 3)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model-dir", type=Path, default=ROOT / "backend/models/speciality_biomedbert")
    parser.add_argument("--test-set", type=Path, default=ROOT / "evaluation/test_set.csv")
    parser.add_argument("--training-set", type=Path, default=ROOT / "training/finetune_data.csv")
    parser.add_argument("--output", type=Path, help="JSON output (default: evaluation/results_<model folder>.json)")
    args = parser.parse_args()

    rows = load_rows(args.test_set)
    with args.test_set.open(encoding="utf-8", newline="") as stream:
        sources = [row.get("source") or "" for row in csv.DictReader(stream)]
    check_no_overlap(rows, args.training_set)
    classifier = SpecialtyClassifier(args.model_dir.resolve(), "cpu")
    labels = list(classifier.labels.values())

    model_pairs, app_pairs, details = [], [], []
    top3_hits = app_any_hits = rejected = urgent_flags = 0
    for text, truth in rows:
        try:
            result = classifier.predict(text)
        except ServiceError as error:
            rejected += 1
            model_pairs.append((truth, "(rejected)"))
            app_pairs.append((truth, "(rejected)"))
            details.append({"text": text, "label": truth, "rejected": error.message})
            continue
        ranked = [p["specialty"] for p in result["predictions"]]
        shown = result["recommended_specialties"]
        model_pairs.append((truth, ranked[0]))
        app_pairs.append((truth, shown[0] if shown else "(none)"))
        top3_hits += truth in ranked
        app_any_hits += truth in shown
        urgent_flags += bool(result["urgent"]["is_urgent"])
        details.append({"text": text, "label": truth, "model_top3": ranked, "shown": shown,
                        "urgent": result["urgent"]["level"], "correct_model": ranked[0] == truth,
                        "correct_shown": truth in shown})

    n = len(rows)
    model_stats, model_macro = per_class(model_pairs, labels)
    app_stats, app_macro = per_class(app_pairs, labels)
    confusion = defaultdict(Counter)
    for truth, predicted in model_pairs:
        confusion[truth][predicted] += 1

    report = {
        "model_dir": str(args.model_dir), "test_set": str(args.test_set.relative_to(ROOT)), "examples": n,
        "model": {"top1_accuracy": round(sum(t == p for t, p in model_pairs) / n, 3),
                  "top3_accuracy": round(top3_hits / n, 3), "macro_f1": model_macro, "per_specialty": model_stats},
        "app_with_rules": {"first_shown_accuracy": round(sum(t == p for t, p in app_pairs) / n, 3),
                           "any_shown_accuracy": round(app_any_hits / n, 3), "macro_f1": app_macro,
                           "per_specialty": app_stats},
        "rejected_by_english_check": rejected, "urgent_alerts": urgent_flags,
        "confusion_matrix": {truth: dict(counts) for truth, counts in confusion.items()},
        "examples_detail": details,
    }
    output = (args.output or ROOT / "evaluation" / f"results_{args.model_dir.resolve().name}.json").resolve()
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"\nModel: {args.model_dir}   Test set: {n} sentences, {len(labels)} specialties")
    print(f"  Model alone      top-1 {report['model']['top1_accuracy']:.1%}   top-3 {report['model']['top3_accuracy']:.1%}   macro-F1 {model_macro:.3f}")
    print(f"  App (with rules) first shown {report['app_with_rules']['first_shown_accuracy']:.1%}   "
          f"any shown {report['app_with_rules']['any_shown_accuracy']:.1%}   macro-F1 {app_macro:.3f}")
    print(f"  Rejected by English check: {rejected}   Urgent alerts: {urgent_flags}\n")
    if any(sources):
        by_source = defaultdict(list)
        for source, (truth, predicted), detail in zip(sources, model_pairs, details):
            detail["source"] = source
            by_source[source].append(truth == predicted)
        report["model"]["top1_by_source"] = {s: {"examples": len(v), "top1_accuracy": round(sum(v) / len(v), 3)}
                                             for s, v in by_source.items()}
        output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        for source, hits in sorted(by_source.items()):
            print(f"  Model top-1 on {source}: {sum(hits) / len(hits):.1%} ({len(hits)} sentences)")
        print()
    print(f"  {'Specialty':20} {'model recall':>12} {'app recall':>11}  most common model mistake")
    for label in labels:
        wrong = [(p, c) for p, c in confusion[label].most_common() if p != label]
        mistake = f"{wrong[0][0]} ({wrong[0][1]})" if wrong else "-"
        print(f"  {label:20} {model_stats[label]['recall']:>12.0%} {app_stats[label]['recall']:>11.0%}  {mistake}")
    print(f"\nFull report: {output.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
