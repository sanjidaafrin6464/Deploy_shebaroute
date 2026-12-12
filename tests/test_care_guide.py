import unittest
import unittest.mock
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.care_guide import DOSE, SECTION_KEYS, CareGuide, LLMWriter, tokenize
from backend.app.config import Settings
from backend.app.main import create_app


class RetrievalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.guide = CareGuide()

    def topics(self, text, specialty=None):
        return [t["id"] for t in self.guide.build(text, specialty)["topics"]]

    def test_knowledge_base_is_bilingual_cited_and_dose_free(self):
        for topic in self.guide.kb.topics:
            self.assertIn(topic.source, self.guide.kb.sources)
            self.assertTrue(self.guide.kb.sources[topic.source]["url"].startswith("https://"))
            for passage in topic.passages:
                self.assertIn(passage["section"], SECTION_KEYS)
                self.assertTrue(passage["en"] and passage["bn"])
                self.assertIsNone(DOSE.search(passage["en"]))
                self.assertTrue(any("ঀ" <= ch <= "৿" for ch in passage["bn"]), passage["id"])

    def test_retrieves_the_right_topic(self):
        self.assertEqual(self.topics("High fever with pain behind my eyes and a rash", "Emergency Medicine")[0], "dengue")
        self.assertEqual(self.topics("I feel burning when I pee and need to go often", "Urology")[0], "uti")
        self.assertEqual(self.topics("Her face is drooping and her speech is slurred", "Neurology")[0], "stroke")

    def test_negated_symptoms_are_ignored(self):
        self.assertNotIn("fever", tokenize("I have no fever"))
        # The negation stops at "but": the itch still counts.
        self.assertIn("itch", tokenize("no fever but my skin is itchy"))
        self.assertEqual(self.guide.build("I have no fever and no cough. I just want a general check-up.", "Cardiology")["status"], "no_guidance")

    def test_weak_evidence_gives_no_guidance_instead_of_a_guess(self):
        for text in ("My knee hurts after playing football", "My phone screen broke and I need a new one"):
            out = self.guide.build(text, "Orthopedics")
            self.assertEqual(out["status"], "no_guidance")
            self.assertEqual(out["sections"], [])
            self.assertTrue(out["message_en"] and out["message_bn"])

    def test_every_item_is_cited_and_sources_are_numbered(self):
        out = self.guide.build("I am always thirsty and pass urine many times at night", "Endocrinology")
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["mode"], "extractive")
        numbers = {s["n"] for s in out["sources"]}
        self.assertEqual(numbers, set(range(1, len(numbers) + 1)))
        for section in out["sections"]:
            self.assertIn(section["key"], SECTION_KEYS)
            self.assertLessEqual(len(section["items"]), 3)
            for item in section["items"]:
                self.assertTrue(item["citations"])
                self.assertTrue(set(item["citations"]) <= numbers)
                self.assertTrue(item["text_en"] and item["text_bn"])

    def test_urgent_flag_is_passed_through(self):
        out = self.guide.build("Pressure in my chest and my left arm aches", "Cardiology", "urgent")
        self.assertTrue(out["emergency_first"])
        self.assertEqual(out["sections"][0]["key"], "warning")


class LLMWriterTests(unittest.TestCase):
    def setUp(self):
        self.llm = LLMWriter("https://example.invalid/v1/chat/completions", "key", "model")
        self.guide = CareGuide(llm=self.llm)
        self.text = "High fever with pain behind my eyes and a rash"

    def test_unsupported_uncited_or_dosed_sentences_are_dropped(self):
        reply = {"sections": {
            "self_care": [
                {"en": "Rest and drink plenty of fluids for your fever.", "bn": "বিশ্রাম নিন ও প্রচুর পানি পান করুন।", "cite": ["dengue#2"]},
                {"en": "Take paracetamol 500 mg twice a day.", "bn": "প্যারাসিটামল খান।", "cite": ["dengue#3"]},
                {"en": "Drink papaya leaf juice to raise platelets quickly.", "bn": "পেঁপে পাতার রস খান।", "cite": ["dengue#2"]},
                {"en": "Rest well.", "bn": "বিশ্রাম নিন।", "cite": []},
                {"en": "Rest and drink fluids.", "bn": "বিশ্রাম নিন।", "cite": ["made-up#9"]},
            ]}}
        with unittest.mock.patch.object(LLMWriter, "_call", return_value=reply):
            out = self.guide.build(self.text, "Emergency Medicine")
        self.assertEqual(out["mode"], "llm")
        texts = [i["text_en"] for s in out["sections"] for i in s["items"]]
        self.assertEqual(texts, ["Rest and drink plenty of fluids for your fever."])

    def test_llm_failure_falls_back_to_extractive(self):
        with unittest.mock.patch.object(LLMWriter, "_call", side_effect=TimeoutError("slow")):
            out = self.guide.build(self.text, "Emergency Medicine")
        self.assertEqual(out["mode"], "extractive")
        self.assertTrue(out["sections"])

    def test_llm_with_nothing_valid_falls_back_to_extractive(self):
        with unittest.mock.patch.object(LLMWriter, "_call", return_value={"sections": {"warning": [{"en": "x", "bn": "y", "cite": []}]}}):
            self.assertEqual(self.guide.build(self.text, "Emergency Medicine")["mode"], "extractive")


class EndpointTests(unittest.TestCase):
    def setUp(self):
        settings = Settings(Path("/no-trained-model"), "cpu", "cpu", "int8", "medium", "facebook/m2m100_418M", False)
        self.context = TestClient(create_app(settings))
        self.client = self.context.__enter__()

    def tearDown(self):
        self.context.__exit__(None, None, None)

    def test_works_without_any_ml_model(self):
        reply = self.client.post("/api/care-guide", json={"english_symptoms": "I have had diarrhoea and vomiting since morning", "specialty": "Gastroenterology"})
        self.assertEqual(reply.status_code, 200)
        body = reply.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["topics"][0]["id"], "diarrhoea")
        self.assertEqual(self.client.get("/api/health").json()["care_guide"]["writer"], "extractive")

    def test_input_validation(self):
        self.assertEqual(self.client.post("/api/care-guide", json={"english_symptoms": "short"}).status_code, 422)
        self.assertEqual(self.client.post("/api/care-guide", json={"english_symptoms": "কয়েক দিন ধরে আমার মাথা ব্যথা করছে।"}).status_code, 422)
        self.assertEqual(self.client.post("/api/care-guide", json={"english_symptoms": "A full sentence about my headache.", "extra": 1}).status_code, 422)
        self.assertEqual(self.client.post("/api/care-guide", json={"english_symptoms": "A full sentence about my headache.", "urgency": "panic"}).status_code, 422)


if __name__ == "__main__":
    unittest.main()
