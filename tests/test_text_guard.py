import unittest
from backend.app.errors import ServiceError
from backend.app.text import EnglishGuard

# A small stand-in for the classifier's vocab.txt (whole words plus "##" pieces).
VOCAB = ["my", "chest", "pain", "back", "ear", "i", "can", "sleep", "fever", "skin", "throat", "vision", "knee",
         "am", "always", "nose", "feel", "swollen", "and", "the", "it", "##s", "##y", "pet", "ache"]


class EnglishGuardTests(unittest.TestCase):
    def setUp(self):
        self.guard = EnglishGuard(VOCAB)

    def test_short_english_is_accepted(self):
        for text in ("My chest hurts", "chest pain", "Fever", "I feel dizzy", "Itchy skin", "Sore throat",
                     "I can't sleep", "Back pain", "Blurry vision", "Swollen knee", "I am always thirsty", "Runny nose"):
            with self.subTest(text=text):
                self.guard.check(text)

    def test_short_banglish_is_rejected(self):
        for text in ("amar buke betha", "matha byatha", "pet e betha korche", "jor ache", "khub kashi hocche", "a b c"):
            with self.assertRaises(ServiceError, msg=text):
                self.guard.check(text)

    def test_bangla_script_is_rejected(self):
        with self.assertRaises(ServiceError):
            self.guard.check("আমার বুকে ব্যথা")

    def test_long_text_still_uses_language_detection(self):
        self.guard.check("I have had a painful cough with fever for three days and feel weak")
        with self.assertRaises(ServiceError):
            self.guard.check("amar onek din dhore kashi ar jor hocche khub kharap lagche")

    def test_short_banglish_rejected_even_where_language_detection_fails(self):
        # langid alone calls "amar buke betha" English; the word check is what rejects it.
        self.assertEqual(self.guard.detector.classify("amar buke betha")[0], "en")
        with self.assertRaises(ServiceError):
            self.guard.check("amar buke betha")

if __name__ == "__main__":
    unittest.main()
