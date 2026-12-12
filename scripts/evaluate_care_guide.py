"""Evaluate the cited care guide's retrieval and grounding. No ML model needed.

    python scripts/evaluate_care_guide.py

1. Retrieval test (evaluation/care_guide_queries.csv): hand-written descriptions with the
   topic that should be retrieved, plus descriptions that should get NO guidance.
   Reports hit@1, hit@2 and false-guidance rate.
2. Specialty test set (evaluation/test_set.csv, 140 sentences): how many descriptions get a
   guide (coverage) and whether the top topic belongs to the true specialty (precision),
   using the specialty the app actually showed (from results_v4.json), the true specialty,
   and no specialty at all.
3. Grounding: every shown sentence must cite a source passage and contain no dose.

Writes evaluation/care_guide_results.json.
"""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.care_guide import DOSE, CareGuide  # noqa: E402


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
        found = [t["id"] for t in guide.build(row["text"], row["specialty"])["topics"]]
        hit1 += bool(found) and found[0] == row["expected_topic"]
        hit2 += row["expected_topic"] in found
        if row["expected_topic"] not in found:
            misses.append({"text": row["text"], "expected": row["expected_topic"], "found": found})
    for row in negatives:
        out = guide.build(row["text"], row["specialty"])
        if out["status"] == "ok":
            false_guidance += 1
            misses.append({"text": row["text"], "expected": None, "found": [t["id"] for t in out["topics"]]})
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
    grounding_items = grounding_ok = 0
    for name, pick in (("app_specialty", lambda r: shown.get(r["text"])),
                       ("true_specialty", lambda r: r["label"]), ("no_specialty", lambda r: None)):
        covered = correct = 0
        for row in test:
            out = guide.build(row["text"], pick(row))
            if out["status"] != "ok":
                continue
            covered += 1
            correct += row["label"] in topics[out["topics"][0]["id"]].specialties
            for section in out["sections"]:
                for item in section["items"]:
                    grounding_items += 1
                    grounding_ok += bool(item["citations"]) and not DOSE.search(item["text_en"]) and not DOSE.search(item["text_bn"])
        results[f"test_set_{name}"] = {"sentences": len(test), "coverage": round(covered / len(test), 3),
                                       "top_topic_matches_true_specialty": round(correct / covered, 3) if covered else None}
    results["grounding"] = {"items_checked": grounding_items, "cited_and_dose_free": round(grounding_ok / grounding_items, 3)}

    (ROOT / "evaluation/care_guide_results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({k: v for k, v in results.items() if k != "retrieval_test"} | {"retrieval_test": {
        k: v for k, v in results["retrieval_test"].items() if k != "misses"}}, indent=2))
    for miss in misses:
        print("MISS:", miss)


if __name__ == "__main__":
    main()
