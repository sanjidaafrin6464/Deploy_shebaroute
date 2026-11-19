import unittest
from backend.app.explain import explain


def fake_scorer(important):
    """Score = 0.2 + 0.3 per important word still present."""
    def score(texts):
        return [0.2 + 0.3 * sum(word in text.lower().split() for word in important) for text in texts]
    return score


class ExplainTests(unittest.TestCase):
    def test_ranks_words_by_score_drop(self):
        words = explain("I have chest pain when I walk", fake_scorer(["chest", "pain"]))
        self.assertEqual([w["word"] for w in words], ["chest", "pain"])
        self.assertAlmostEqual(words[0]["weight"], 0.3, places=3)

    def test_filler_words_are_never_shown(self):
        words = explain("I have the pain", fake_scorer(["i", "have", "the", "pain"]))
        self.assertEqual([w["word"] for w in words], ["pain"])

    def test_at_most_three_words(self):
        words = explain("chest pain arm sweat jaw", fake_scorer(["chest", "pain", "arm", "sweat", "jaw"]))
        self.assertEqual(len(words), 3)

    def test_no_influential_words(self):
        self.assertEqual(explain("rash on arm", lambda texts: [0.5] * len(texts)), [])
        self.assertEqual(explain("I have it", fake_scorer([])), [])


if __name__ == "__main__":
    unittest.main()
