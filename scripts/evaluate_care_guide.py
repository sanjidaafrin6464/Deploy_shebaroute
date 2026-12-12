"""Evaluate the care guide's retrieval step and its knowledge base. No ML model or API key needed.

    python scripts/evaluate_care_guide.py

1. Retrieval test (evaluation/care_guide_queries.csv): hand-written descriptions with the
   topic that should be retrieved, plus descriptions that should get NO guidance.
   Reports hit@1, hit@2 and false-guidance rate.
2. Specialty test set (evaluation/test_set.csv, 140 sentences): how many descriptions get a
   guide (coverage) and whether the top topic belongs to the true specialty (precision),
   using the specialty the app actually showed (from results_v4.json), the true specialty,
   and no specialty at all.
3. Knowledge base: every passage is bilingual, cited and dose-free.
The generation step (LLM) is checked by its validator on every call; see tests/test_care_guide.py.

Writes evaluation/care_guide_results.json.
"""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.care_guide import DOSE, CareGuide  # noqa: E402


def found(guide, text, specialty):
    return [hit.topic.id for hit in guide.retriever.search(text, specialty)[0]]


def main():
    guide = CareGuide()
    topics = {t.id: t for t in guide.kb.topics}
    results = {"knowledge_base": {"topics": len(topics), "sources": len(guide.kb.sources),
                                  "passages": sum(len(t.passages) for t in topics.values())}}

    # 1. Retrieval test.
    rows = list(csv.DictReader((ROOT / "evaluation/care_guide_queries.csv").open(encoding="utf-8")))
    positives = [r for r in rows if r["expected_topic"]]
    negatives = [r for r in rows if not r["expected_topic"]]
    hit1 = hit2 = false_guidance = 0
    misses = []
    for row in positives:
        ids = found(guide, row["text"], row["specialty"])
        hit1 += bool(ids) and ids[0] == row["expected_topic"]
        hit2 += row["expected_topic"] in ids
        if row["expected_topic"] not in ids:
            misses.append({"text": row["text"], "expected": row["expected_topic"], "found": ids})
    for row in negatives:
        ids = found(guide, row["text"], row["specialty"])
        if ids:
            false_guidance += 1
            misses.append({"text": row["text"], "expected": None, "found": ids})
    results["retrieval_test"] = {"positives": len(positives), "negatives": len(negatives),
                                 "hit_at_1": round(hit1 / len(positives), 3), "hit_at_2": round(hit2 / len(positives), 3),
                                 "false_guidance_rate": round(false_guidance / len(negatives), 3) if negatives else None,
                                 "misses": misses}

    # 2. Specialty test set.
    test = list(csv.DictReader((ROOT / "evaluation/test_set.csv").open(encoding="utf-8")))
    shown = {}
    detail = ROOT / "evaluation/results_v4.json"
    if detail.is_file():
        for item in json.loads(detail.read_text()).get("examples_detail", []):
            if item.get("shown"):
                shown[item["text"]] = item["shown"][0]
    for name, pick in (("app_specialty", lambda r: shown.get(r["text"])),
                       ("true_specialty", lambda r: r["label"]), ("no_specialty", lambda r: None)):
        covered = correct = 0
        for row in test:
            ids = found(guide, row["text"], pick(row))
            if not ids:
                continue
            covered += 1
            correct += row["label"] in topics[ids[0]].specialties
        results[f"test_set_{name}"] = {"sentences": len(test), "coverage": round(covered / len(test), 3),
                                       "top_topic_matches_true_specialty": round(correct / covered, 3) if covered else None}
    passages = [p for t in topics.values() for p in t.passages]
    results["knowledge_base_checks"] = {"passages": len(passages),
                                        "bilingual": sum(bool(p["en"] and p["bn"]) for p in passages),
                                        "dose_free": sum(not DOSE.search(p["en"]) and not DOSE.search(p["bn"]) for p in passages),
                                        "with_source_url": sum(guide.kb.sources[t.source]["url"].startswith("https://") for t in topics.values() for _ in t.passages)}

    (ROOT / "evaluation/care_guide_results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({k: v for k, v in results.items() if k != "retrieval_test"} | {"retrieval_test": {
        k: v for k, v in results["retrieval_test"].items() if k != "misses"}}, indent=2))
    for miss in misses:
        print("MISS:", miss)


if __name__ == "__main__":
    main()
