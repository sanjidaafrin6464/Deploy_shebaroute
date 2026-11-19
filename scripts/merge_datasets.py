"""Merge the raw training datasets into one training file plus a real-data holdout.

Reads every CSV / TSV / JSON / JSONL file in training/raw/, auto-detects the text
and label columns, maps the old 15-label set onto the model's 14 specialties,
adds training/finetune_data.csv, removes duplicates and any sentence that is in
evaluation/test_set.csv, then holds out 10% of the real (raw) data, stratified
by label, as evaluation/real_holdout.csv.

Usage:
  python scripts/merge_datasets.py
  python scripts/merge_datasets.py --text-column symptoms --label-column speciality
"""
import argparse
import csv
import json
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SPECIALTIES = [
    "Cardiology", "Dermatology", "ENT", "Emergency Medicine", "Endocrinology", "Gastroenterology",
    "Mental Health", "Neurology", "Oncology", "Ophthalmology", "Orthopedics", "Pulmonology",
    "Rheumatology", "Urology",
]
# Old 15-label set -> current specialties. None means the label is dropped.
OLD_LABEL_MAP = {
    "Audiology": "ENT",
    "Critical Care": "Emergency Medicine",
    "Toxicology": "Emergency Medicine",
    "Dermatology": "Dermatology",
    "Endocrinology": "Endocrinology",
    "Gastroenterology": "Gastroenterology",
    "Mental Health": "Mental Health",
    "Oncology": "Oncology",
    "Urology": "Urology",
    "Anesthesiology": None,
    "Child Health": None,
    "Dentistry": None,
    "General Medicine": None,
    "Hematology": None,
    "Infectious Diseases": None,
}
TEXT_NAMES = ("text", "symptom", "symptoms", "description", "sentence", "query", "complaint", "input", "patient_text")
LABEL_NAMES = ("label", "labels", "specialty", "speciality", "specialities", "specialties", "department", "class", "target", "category")
LABEL_LOOKUP = {name.lower(): name for name in SPECIALTIES}
LABEL_LOOKUP.update({name.lower(): name for name in OLD_LABEL_MAP})


def norm_key(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def canonical_label(raw: str) -> str:
    cleaned = re.sub(r"\s+", " ", raw.strip().replace("_", " "))
    return LABEL_LOOKUP.get(cleaned.lower(), cleaned)


def read_records(path: Path):
    suffix = path.suffix.lower()
    if suffix in (".csv", ".tsv", ".txt"):
        with path.open(encoding="utf-8-sig", newline="") as stream:
            sample = stream.read(8192)
            stream.seek(0)
            dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|") if suffix != ".tsv" else csv.excel_tab
            return list(csv.DictReader(stream, dialect=dialect))
    if suffix == ".jsonl":
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if suffix == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):  # {"data": [...]} or {"text": [...], "label": [...]}
            lists = [value for value in data.values() if isinstance(value, list)]
            if len(lists) == 1 and isinstance(lists[0][0], dict):
                return lists[0]
            keys = [key for key, value in data.items() if isinstance(value, list)]
            return [dict(zip(keys, values)) for values in zip(*(data[key] for key in keys))]
        return data
    raise SystemExit(f"{path.name}: unsupported file type. Export it as CSV (or JSON / JSONL) first.")


def detect_columns(records, text_column=None, label_column=None):
    columns = list(records[0].keys())
    lower = {column.lower().strip(): column for column in columns}

    def by_name(names):
        return next((lower[name] for name in names if name in lower), None)

    def mean_length(column):
        values = [str(r.get(column) or "") for r in records[:2000]]
        return sum(map(len, values)) / max(1, len(values))

    def distinct(column):
        return len({str(r.get(column) or "").strip() for r in records})

    text = text_column or by_name(TEXT_NAMES) or max(columns, key=mean_length)
    if label_column:
        label = label_column
    else:
        label = by_name(LABEL_NAMES)
        if label is None:  # the column whose values look most like specialty names
            def label_score(column):
                values = [str(r.get(column) or "") for r in records[:2000]]
                return sum(canonical_label(v) in LABEL_LOOKUP.values() for v in values)
            candidates = [c for c in columns if c != text and 1 < distinct(c) <= 50]
            label = max(candidates, key=label_score) if candidates else None
    if text not in columns or label not in columns:
        raise SystemExit(f"Could not find the text/label columns among {columns}. Use --text-column / --label-column.")
    return text, label


def stratified_holdout(rows, fraction, seed):
    by_label = defaultdict(list)
    for row in rows:
        by_label[row["label"]].append(row)
    rng = random.Random(seed)
    held, kept = [], []
    for label in sorted(by_label):
        group = by_label[label][:]
        rng.shuffle(group)
        count = round(len(group) * fraction)
        if len(group) >= 2:
            count = max(1, count)
        held.extend(group[:count])
        kept.extend(group[count:])
    return held, kept


def write_csv(path: Path, rows, fields):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--raw-dir", type=Path, default=ROOT / "training/raw")
    parser.add_argument("--extra", type=Path, default=ROOT / "training/finetune_data.csv")
    parser.add_argument("--test-set", type=Path, default=ROOT / "evaluation/test_set.csv")
    parser.add_argument("--train-out", type=Path, default=ROOT / "training/combined_train.csv")
    parser.add_argument("--holdout-out", type=Path, default=ROOT / "evaluation/real_holdout.csv")
    parser.add_argument("--holdout-fraction", type=float, default=0.10)
    parser.add_argument("--text-column")
    parser.add_argument("--label-column")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    files = sorted(p for p in args.raw_dir.glob("*") if p.is_file() and not p.name.startswith("."))
    if not files:
        raise SystemExit(f"No datasets in {args.raw_dir}. Put the old (15-label) and new (14-label) files there.")

    real = []  # rows from the raw datasets
    for path in files:
        records = read_records(path)
        if not records:
            print(f"{path.name}: empty, skipped")
            continue
        text_col, label_col = detect_columns(records, args.text_column, args.label_column)
        labels = Counter(canonical_label(str(r.get(label_col) or "")) for r in records)
        old_style = any(label in OLD_LABEL_MAP and label not in SPECIALTIES for label in labels)
        source = f"{path.stem}"
        print(f"\n{path.name}: {len(records)} rows, text column '{text_col}', label column '{label_col}', "
              f"{len(labels)} labels ({'old 15-label set, mapping applied' if old_style else 'current labels'})")
        print(f"  {'label':22} {'rows':>6}  -> result")
        report = Counter()
        for label, count in sorted(labels.items(), key=lambda item: -item[1]):
            if label in SPECIALTIES and not (old_style and label not in OLD_LABEL_MAP):
                target = label
            elif label in OLD_LABEL_MAP:
                target = OLD_LABEL_MAP[label]
            else:
                target = None
            outcome = "dropped" if target is None else ("kept" if target == label else f"-> {target}")
            print(f"  {label or '(blank)':22} {count:>6}  {outcome}")
            report["dropped" if target is None else "kept"] += count
        print(f"  kept {report['kept']}, dropped {report['dropped']}")
        for record in records:
            text = re.sub(r"\s+", " ", str(record.get(text_col) or "")).strip()
            label = canonical_label(str(record.get(label_col) or ""))
            target = label if label in SPECIALTIES and not (old_style and label not in OLD_LABEL_MAP) else OLD_LABEL_MAP.get(label)
            if text and target:
                real.append({"text": text, "label": target, "source": source})

    with args.test_set.open(encoding="utf-8", newline="") as stream:
        test_keys = {norm_key(row["text"]) for row in csv.DictReader(stream)}
    with args.extra.open(encoding="utf-8", newline="") as stream:
        extra = [{"text": row["text"].strip(), "label": row["label"], "source": args.extra.stem} for row in csv.DictReader(stream)]

    # Duplicates: the same sentence with the same label is kept once; a sentence
    # given different labels is ambiguous and removed entirely.
    labels_for = defaultdict(set)
    for row in real + extra:
        labels_for[norm_key(row["text"])].add(row["label"])
    conflicting = {key for key, labels in labels_for.items() if len(labels) > 1}
    seen, in_test, dupes, conflicts = set(), 0, 0, 0
    clean_real, clean_extra = [], []
    for row, bucket in [(r, clean_real) for r in real] + [(r, clean_extra) for r in extra]:
        key = norm_key(row["text"])
        if key in test_keys:
            in_test += 1
        elif key in conflicting:
            conflicts += 1
        elif key in seen:
            dupes += 1
        else:
            seen.add(key)
            bucket.append(row)
    print(f"\nCleaning: removed {dupes} duplicates, {conflicts} rows whose sentence had conflicting labels, "
          f"{in_test} rows that are in {args.test_set.name}")

    holdout, train_real = stratified_holdout(clean_real, args.holdout_fraction, args.seed)
    train = train_real + clean_extra
    random.Random(args.seed).shuffle(train)
    write_csv(args.train_out, train, ["text", "label"])
    write_csv(args.holdout_out, holdout, ["text", "label", "source"])

    train_counts, hold_counts = Counter(r["label"] for r in train), Counter(r["label"] for r in holdout)
    print(f"\n  {'specialty':22} {'train':>6} {'holdout':>8}")
    for label in SPECIALTIES:
        print(f"  {label:22} {train_counts[label]:>6} {hold_counts[label]:>8}")
    print(f"  {'total':22} {len(train):>6} {len(holdout):>8}")
    print(f"\nHoldout by source: {dict(Counter(r['source'] for r in holdout))}")
    print(f"Wrote {args.train_out} and {args.holdout_out}")


if __name__ == "__main__":
    main()
