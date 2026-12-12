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
        return [hit.topic.id for hit in self.guide.retriever.search(text, specialty)[0]]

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

    def test_no_llm_means_no_guide(self):
        out = self.guide.build("I am always thirsty and pass urine many times at night", "Endocrinology")
        self.assertEqual(out["status"], "unavailable")
        self.assertEqual(out["sections"], [])
        self.assertTrue(out["message_en"] and out["message_bn"])
        self.assertEqual(out["topics"][0]["id"], "diabetes")


def reply(*items, section="self_care"):
    return {"sections": {section: list(items)}}


class LLMWriterTests(unittest.TestCase):
    def setUp(self):
        self.guide = CareGuide(llm=LLMWriter("https://example.invalid/v1/chat/completions", "key", "model"))
        self.text = "High fever with pain behind my eyes and a rash"

    def build(self, answer, text=None, specialty="Emergency Medicine", urgency=None):
        with unittest.mock.patch.object(LLMWriter, "_call", return_value=answer):
            return self.guide.build(text or self.text, specialty, urgency)

    def test_good_sentences_are_cited_and_sources_numbered(self):
        out = self.build({"sections": {
            "warning": [{"en": "If the fever goes down but stomach pain becomes severe or the gums bleed, go to a hospital immediately.",
                         "bn": "জ্বর কমার পর পেটে তীব্র ব্যথা হলে বা মাড়ি দিয়ে রক্ত পড়লে এখনই হাসপাতালে যান।", "cite": ["dengue#0"]}],
            "self_care": [{"en": "Rest and drink plenty of fluids for your fever.", "bn": "বিশ্রাম নিন ও প্রচুর পানি পান করুন।", "cite": ["dengue#2"]}]}},
            urgency="urgent")
        self.assertEqual((out["status"], out["mode"]), ("ok", "llm"))
        self.assertTrue(out["emergency_first"])
        self.assertEqual([s["key"] for s in out["sections"]], ["warning", "self_care"])
        self.assertEqual([s["n"] for s in out["sources"]], [1])
        for section in out["sections"]:
            for item in section["items"]:
                self.assertEqual(item["citations"], [1])

    def test_unsupported_uncited_or_dosed_sentences_are_dropped(self):
        out = self.build(reply(
            {"en": "Rest and drink plenty of fluids for your fever.", "bn": "বিশ্রাম নিন ও প্রচুর পানি পান করুন।", "cite": ["dengue#2"]},
            {"en": "Take paracetamol 500 mg twice a day.", "bn": "প্যারাসিটামল খান।", "cite": ["dengue#3"]},
            {"en": "Drink papaya leaf juice to raise platelets quickly.", "bn": "পেঁপে পাতার রস খান।", "cite": ["dengue#2"]},
            {"en": "Rest well.", "bn": "বিশ্রাম নিন।", "cite": []},
            {"en": "Rest and drink fluids.", "bn": "বিশ্রাম নিন।", "cite": ["made-up#9"]}))
        texts = [i["text_en"] for s in out["sections"] for i in s["items"]]
        self.assertEqual(texts, ["Rest and drink plenty of fluids for your fever."])

    def test_condition_names_are_never_shown_unless_the_patient_said_them(self):
        out = self.build(reply(
            {"en": "Rest and drink plenty of fluids, as advised for dengue.", "bn": "বিশ্রাম নিন ও প্রচুর পানি পান করুন।", "cite": ["dengue#2"]},
            {"en": "Rest and drink plenty of fluids for your fever.", "bn": "ডেঙ্গুতে বিশ্রাম নিন ও প্রচুর পানি পান করুন।", "cite": ["dengue#2"]},
            {"en": "Rest and drink plenty of fluids for your fever.", "bn": "বিশ্রাম নিন ও প্রচুর পানি পান করুন।", "cite": ["dengue#2"]}))
        self.assertEqual([i["text_bn"] for s in out["sections"] for i in s["items"]], ["বিশ্রাম নিন ও প্রচুর পানি পান করুন।"])
        # The patient named it, so repeating their own word is not a diagnosis.
        own = self.build(reply({"en": "If you have diabetes, ask for regular checks of your feet, kidneys and eyes.",
                                "bn": "ডায়াবেটিস থাকলে নিয়মিত পা, কিডনি ও চোখ পরীক্ষা করান।", "cite": ["diabetes#1"]}, section="ask"),
                         text="I have diabetes and I am very thirsty all the time", specialty="Endocrinology")
        self.assertEqual(own["status"], "ok")

    def test_source_labels_do_not_name_a_condition(self):
        out = self.build(reply({"en": "Rest and drink plenty of fluids for your fever.", "bn": "বিশ্রাম নিন।", "cite": ["dengue#2"]}))
        source = out["sources"][0]
        self.assertNotIn("title", source)
        self.assertNotIn("engue", source["label_en"] + source["label_bn"])
        self.assertTrue(source["url"].startswith("https://"))

    def test_llm_failure_or_empty_answer_shows_no_guide(self):
        with unittest.mock.patch.object(LLMWriter, "_call", side_effect=TimeoutError("slow")):
            self.assertEqual(self.guide.build(self.text, "Emergency Medicine")["status"], "unavailable")
        self.assertEqual(self.build(reply({"en": "x", "bn": "y", "cite": []}))["status"], "unavailable")

    def test_prompt_contains_only_retrieved_passages(self):
        hits, _ = self.guide.retriever.search(self.text, "Emergency Medicine")
        prompt = self.guide.llm._prompt(self.text, hits)
        self.assertIn("[dengue#0]", prompt)
        self.assertNotIn("[uti#0]", prompt)
        self.assertIn("NEVER name any disease", prompt)


class EndpointTests(unittest.TestCase):
    def setUp(self):
        settings = Settings(Path("/no-trained-model"), "cpu", "cpu", "int8", "medium", "facebook/m2m100_418M", False)
        self.context = TestClient(create_app(settings))
        self.client = self.context.__enter__()

    def tearDown(self):
        self.context.__exit__(None, None, None)

    def test_retrieval_runs_without_any_ml_model(self):
        reply = self.client.post("/api/care-guide", json={"english_symptoms": "I have had diarrhoea and vomiting since morning", "specialty": "Gastroenterology"})
        self.assertEqual(reply.status_code, 200)
        body = reply.json()
        # No LLM key in tests: retrieval runs, but no guide is shown without the generation step.
        self.assertEqual(body["status"], "unavailable")
        self.assertEqual(body["topics"][0]["id"], "diarrhoea")
        self.assertEqual(self.client.get("/api/health").json()["care_guide"]["status"], "not_configured")

    def test_input_validation(self):
        self.assertEqual(self.client.post("/api/care-guide", json={"english_symptoms": "short"}).status_code, 422)
        self.assertEqual(self.client.post("/api/care-guide", json={"english_symptoms": "কয়েক দিন ধরে আমার মাথা ব্যথা করছে।"}).status_code, 422)
        self.assertEqual(self.client.post("/api/care-guide", json={"english_symptoms": "A full sentence about my headache.", "extra": 1}).status_code, 422)
        self.assertEqual(self.client.post("/api/care-guide", json={"english_symptoms": "A full sentence about my headache.", "urgency": "panic"}).status_code, 422)


if __name__ == "__main__":
    unittest.main()
