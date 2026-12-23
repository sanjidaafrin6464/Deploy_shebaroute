import csv
import unittest
from collections import defaultdict
from pathlib import Path

from backend.app.labels import public_label, public_prediction

ROOT = Path(__file__).resolve().parents[1]


def prediction(top="Emergency Medicine", recommended=("Emergency Medicine",), rows=None, signal=.62, reasons=()):
    return {"predictions": [{"rank": 1, "specialty": top, "score": .62}, {"rank": 2, "specialty": "Urology", "score": .1},
                            {"rank": 3, "specialty": "Neurology", "score": .05}],
            "recommended_specialties": list(recommended), "primary_specialty": recommended[0],
            "explanation": {"specialty": recommended[0], "words": []},
            "display_scores": rows if rows is not None else [{"specialty": "Urology", "score": .1, "recommended": False, "source": "model"},
                                                              {"specialty": "Neurology", "score": .05, "recommended": False, "source": "model"}],
            "emergency_signal": signal, "urgent": {"level": "caution", "reasons": list(reasons)}}


class PublicNames(unittest.TestCase):
    def test_label_is_renamed_everywhere_patients_see_it(self):
        out = public_prediction(prediction(reasons=["The model ranked Emergency Medicine first for this description."]))
        self.assertNotIn("Emergency Medicine", repr(out))
        self.assertEqual(out["primary_specialty"], "General Medicine")
        self.assertEqual(out["predictions"][0]["specialty"], "General Medicine")
        self.assertEqual(out["urgent"]["reasons"], ["The model rated this description as possibly urgent."])

    def test_general_medicine_becomes_the_suggested_card_once(self):
        out = public_prediction(prediction())
        self.assertEqual(out["display_scores"][0], {"specialty": "General Medicine", "score": .62, "recommended": True, "source": "model"})
        self.assertEqual(len(out["display_scores"]), 3)
        self.assertIsNone(out["emergency_signal"])  # the same number is not shown twice

    def test_a_real_specialist_suggestion_is_left_alone(self):
        rows = [{"specialty": "Cardiology", "score": .3, "recommended": True, "source": "rule"}]
        out = public_prediction(prediction(recommended=("Cardiology",), rows=rows, signal=.5))
        self.assertEqual(out["display_scores"], rows)
        self.assertEqual(out["emergency_signal"], .5)

    def test_old_name_from_an_old_page_still_works(self):
        self.assertEqual(public_label("Emergency Medicine"), "General Medicine")
        self.assertEqual(public_label("Cardiology"), "Cardiology")
        self.assertIsNone(public_label(None))


class DemoCatalogue(unittest.TestCase):
    def test_every_specialty_in_every_area_with_unique_names(self):
        rows = list(csv.DictReader((ROOT / "backend/data/demo_doctors.csv").open(encoding="utf-8")))
        areas = {row["area"] for row in rows}
        by_specialty = defaultdict(set)
        for row in rows:
            by_specialty[row["specialty"]].add(row["area"])
        self.assertEqual(len(areas), 15)
        self.assertEqual(len(by_specialty), 14)
        self.assertIn("General Medicine", by_specialty)
        self.assertNotIn("Emergency Medicine", by_specialty)
        self.assertTrue(all(found == areas for found in by_specialty.values()))
        self.assertEqual(len({row["doctor_name"] for row in rows}), len(rows))
        self.assertTrue(all(row["fictional_hospital_name"].startswith("DEMO ") for row in rows))


if __name__ == "__main__":
    unittest.main()
