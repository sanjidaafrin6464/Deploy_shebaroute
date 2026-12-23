import unittest
from backend.app.safety import primary_specialty, recommend, specialist_view, urgent_reasons

LABELS = ["Cardiology", "Dermatology", "ENT", "Emergency Medicine", "Endocrinology", "Gastroenterology", "Mental Health",
          "Neurology", "Oncology", "Ophthalmology", "Orthopedics", "Pulmonology", "Rheumatology", "Urology"]


def ranked(*pairs):
    return [{"rank": i + 1, "specialty": name, "score": score} for i, (name, score) in enumerate(pairs)]


class UrgentRuleTests(unittest.TestCase):
    def specialties(self, text):
        return [rule.specialty for rule in urgent_reasons(text)]

    def test_chest_pain_wordings_all_point_to_cardiology(self):
        for text in ("I have chest pain", "I have pain in my chest", "My chest hurts a lot", "tightness in my chest",
                     "Chest pain spreading to my left arm with sweating", "a heavy pressure on my chest"):
            self.assertIn("Cardiology", self.specialties(text), text)

    def test_negated_symptoms_are_ignored(self):
        self.assertEqual(self.specialties("I have no chest pain but my stomach hurts"), [])
        self.assertEqual(self.specialties("I don't have any shortness of breath"), [])

    def test_other_red_flags(self):
        self.assertIn("Pulmonology", self.specialties("I have difficulty breathing since morning"))
        self.assertIn("Neurology", self.specialties("My face is drooping and my speech is slurred"))
        self.assertIn("Neurology", self.specialties("Severe headache and my left side feels numb"))
        self.assertIn("Neurology", self.specialties("I fainted this morning"))
        self.assertIn("Gastroenterology", self.specialties("I am vomiting blood"))
        self.assertIn("Pulmonology", self.specialties("I am coughing up blood"))
        self.assertIn("Mental Health", self.specialties("I feel sad and I want to die"))
        self.assertIn("Emergency Medicine", self.specialties("My child swallowed bleach"))

    def test_loss_of_consciousness_and_fits(self):
        for text in ("I had a fit and lost consciousness for a few minutes", "He blacked out at work",
                     "My son has fits", "She keeps losing consciousness"):
            self.assertIn("Neurology", self.specialties(text), text)

    def test_severe_allergic_swelling_is_an_emergency(self):
        for text in ("My face and lips are swelling after a bee sting", "I was stung and now my throat feels swollen",
                     "After eating prawns my allergy makes it hard to breathe"):
            self.assertIn("Emergency Medicine", self.specialties(text), text)

    def test_everyday_symptoms_are_not_flagged(self):
        for text in ("I have a skin rash that itches", "My knee hurts when I climb stairs", "I cough a lot at night",
                     "My vision is blurry", "I have burning when I urinate", "My seasonal allergies give me a runny nose",
                     "My face is swollen from a tooth infection", "I have a skin allergy rash"):
            self.assertEqual(self.specialties(text), [], text)


class RecommendTests(unittest.TestCase):
    def test_chest_pain_is_urgent_cardiology_even_when_model_says_emergency(self):
        result = recommend("I have chest pain", ranked(("Emergency Medicine", .71), ("Urology", .05), ("Pulmonology", .05)), LABELS)
        self.assertEqual(result["recommended_specialties"], ["Cardiology"])
        self.assertTrue(result["urgent"]["is_urgent"])
        self.assertEqual(result["urgent"]["level"], "urgent")
        self.assertIn("999", result["urgent"]["message"])

    def test_same_meaning_gives_same_answer(self):
        a = recommend("I have chest pain", ranked(("Emergency Medicine", .71), ("Urology", .05), ("Pulmonology", .05)), LABELS)
        b = recommend("My chest hurts", ranked(("Emergency Medicine", .42), ("Cardiology", .18), ("Pulmonology", .06)), LABELS)
        self.assertEqual(a["recommended_specialties"][0], b["recommended_specialties"][0])

    def test_rule_plus_strong_model_alternative_shows_both(self):
        result = recommend("Burning pain in my chest after eating",
                           ranked(("Emergency Medicine", .46), ("Gastroenterology", .22), ("Cardiology", .05)), LABELS)
        self.assertEqual(result["recommended_specialties"], ["Cardiology", "Gastroenterology"])

    def test_close_call_shows_both(self):
        result = recommend("itchy patches", ranked(("Dermatology", .40), ("Rheumatology", .30), ("ENT", .10)), LABELS)
        self.assertEqual(result["recommended_specialties"], ["Dermatology", "Rheumatology"])
        self.assertTrue(result["close_call"])
        self.assertIsNone(result["urgent"]["level"])

    def test_clear_winner_shows_one(self):
        result = recommend("I have a skin rash that itches", ranked(("Dermatology", .64), ("ENT", .06), ("Urology", .05)), LABELS)
        self.assertEqual(result["recommended_specialties"], ["Dermatology"])
        self.assertFalse(result["close_call"])

    def test_model_only_emergency_is_a_caution_not_an_alarm(self):
        result = recommend("I have no chest pain but my stomach hurts",
                           ranked(("Emergency Medicine", .51), ("Gastroenterology", .16), ("Urology", .05)), LABELS)
        self.assertEqual(result["urgent"]["level"], "caution")
        self.assertFalse(result["urgent"]["is_urgent"])
        self.assertEqual(result["recommended_specialties"], ["Gastroenterology"])

    def test_falls_back_to_emergency_medicine_when_nothing_else_is_credible(self):
        result = recommend("odd feeling", ranked(("Emergency Medicine", .20), ("Urology", .12), ("Pulmonology", .08)), LABELS)
        self.assertEqual(result["recommended_specialties"], ["Emergency Medicine"])

    def test_rule_specialty_missing_from_model_is_skipped(self):
        result = recommend("I have chest pain", ranked(("Critical Care", .9), ("General Medicine", .05), ("Toxicology", .02)),
                           ["Critical Care", "General Medicine", "Toxicology"])
        self.assertNotIn("Cardiology", result["recommended_specialties"])
        self.assertTrue(result["urgent"]["is_urgent"])


class ModelAndRulesAgreeTests(unittest.TestCase):
    """A clear model answer stays the suggested doctor; an urgent rule adds the alarm and a second option."""

    def test_clear_model_answer_stays_first_when_a_rule_fires(self):
        result = recommend("My chest feels tight and I wheeze when there is dust",
                           ranked(("Pulmonology", .62), ("Cardiology", .20), ("ENT", .05)), LABELS)
        self.assertEqual(result["recommended_specialties"], ["Pulmonology", "Cardiology"])
        self.assertEqual(result["primary_specialty"], "Pulmonology")
        self.assertTrue(result["urgent"]["is_urgent"])  # the 999 warning is unchanged

    def test_rule_specialty_outside_the_model_top_three_is_second(self):
        result = recommend("I have been coughing blood and losing weight",
                           ranked(("Oncology", .55), ("Emergency Medicine", .20), ("Endocrinology", .05)), LABELS)
        self.assertEqual(result["recommended_specialties"], ["Oncology", "Pulmonology"])
        self.assertTrue(result["urgent"]["is_urgent"])

    def test_unsure_model_lets_the_rule_lead(self):
        result = recommend("I have chest pain", ranked(("Pulmonology", .22), ("Gastroenterology", .18), ("ENT", .10)), LABELS)
        self.assertEqual(result["recommended_specialties"][0], "Cardiology")

    def test_rule_agreeing_with_the_model_changes_nothing(self):
        result = recommend("I have chest pain when I walk", ranked(("Cardiology", .70), ("Pulmonology", .10), ("ENT", .05)), LABELS)
        self.assertEqual(result["recommended_specialties"], ["Cardiology"])

    def test_primary_specialty_is_never_emergency_when_a_specialist_is_suggested(self):
        self.assertEqual(primary_specialty(["Cardiology", "Gastroenterology"], []), "Cardiology")
        self.assertEqual(primary_specialty(["Emergency Medicine"], []), "Emergency Medicine")
        self.assertEqual(primary_specialty([], ranked(("Urology", .4))), "Urology")
        result = recommend("odd feeling", ranked(("Emergency Medicine", .20), ("Urology", .12), ("Pulmonology", .08)), LABELS)
        self.assertEqual(result["primary_specialty"], "Emergency Medicine")


class SpecialistViewTests(unittest.TestCase):
    """The scores card must agree with the advice: what's suggested comes first, Emergency Medicine is never a row."""
    SCORES = {"Emergency Medicine": .721, "Urology": .051, "Pulmonology": .037, "Cardiology": .021, "Gastroenterology": .02}

    def test_rule_pick_outside_top_three_is_listed_first(self):
        view = specialist_view(self.SCORES, ["Cardiology"], ["Cardiology"])
        rows = view["display_scores"]
        self.assertEqual([r["specialty"] for r in rows], ["Cardiology", "Urology", "Pulmonology"])
        self.assertEqual((rows[0]["recommended"], rows[0]["source"]), (True, "rule"))
        self.assertFalse(rows[1]["recommended"])
        self.assertAlmostEqual(view["emergency_signal"], .721)

    def test_emergency_medicine_is_never_a_row(self):
        view = specialist_view(self.SCORES, ["Urology", "Pulmonology"], [])
        names = [r["specialty"] for r in view["display_scores"]]
        self.assertNotIn("Emergency Medicine", names)
        self.assertEqual(names[:2], ["Urology", "Pulmonology"])
        self.assertTrue(all(r["source"] == "model" for r in view["display_scores"]))

    def test_emergency_only_advice_still_lists_best_specialists(self):
        view = specialist_view(self.SCORES, ["Emergency Medicine"], [])
        self.assertEqual([r["specialty"] for r in view["display_scores"]], ["Urology", "Pulmonology", "Cardiology"])
        self.assertFalse(any(r["recommended"] for r in view["display_scores"]))


if __name__ == "__main__":
    unittest.main()
