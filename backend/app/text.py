import re
from pathlib import Path
import unicodedata
from .errors import ServiceError

BENGALI = re.compile(r"[\u0980-\u09FF]")


def clean_text(value: str) -> str:
    # Exactly the whitespace collapsing/stripping used by the training notebook.
    return re.sub(r"\s+", " ", value).strip()


def english_script_check(text: str):
    if not any(c.isalpha() for c in text):
        raise ServiceError("Describe your symptoms in English words.", "english_required")
    if any(c.isalpha() and "LATIN" not in unicodedata.name(c, "") for c in text):
        raise ServiceError("Please translate your symptoms to English before prediction.", "english_required")


# langid is unreliable on very short phrases such as "My chest hurts".
SHORT_TEXT_WORDS = 6
WORD = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
ENGLISH_REQUIRED = ("The text could not be verified as English. Review the translation or describe your symptoms "
                    "in a full English sentence.")
SYMPTOM_WORDS = Path(__file__).resolve().parents[1] / "data" / "english_symptom_words.txt"


def load_symptom_words(path: Path = SYMPTOM_WORDS) -> set:
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    return {line.strip().lower() for line in lines if line.strip() and not line.startswith("#")}


class EnglishGuard:
    def __init__(self, vocabulary=None):
        from langid.langid import LanguageIdentifier, model
        self.detector = LanguageIdentifier.from_modelstring(model, norm_probs=True)
        # Whole words the classifier's tokenizer knows, plus common symptom words. Used for short texts.
        self.vocabulary = None
        if vocabulary:
            self.vocabulary = {word.lower() for word in vocabulary if not word.startswith("##")} | load_symptom_words()

    def check(self, text: str):
        english_script_check(text)
        words = WORD.findall(text)
        if self.vocabulary is not None and len(words) < SHORT_TEXT_WORDS:
            # Short text: most words must be known English words. Single letters other than
            # "I" prove nothing ("pet e betha" is Banglish), so they aren't counted.
            counted = [w.lower().split("'")[0] for w in words if len(w) > 1 or w.lower() == "i"]
            if counted and sum(w in self.vocabulary for w in counted) * 2 > len(counted):
                return
            raise ServiceError(ENGLISH_REQUIRED, "english_required")
        language, _ = self.detector.classify(text)
        if language == "en":
            return
        raise ServiceError(ENGLISH_REQUIRED, "english_required")
