"""Look-up tables for a call: symptoms, follow-up questions and places. Plain CSV, no model."""
from __future__ import annotations

import csv
import difflib
import re
from pathlib import Path

from ..booking_agent import AREA_BN
from ..safety import EMERGENCY_LABEL, NEGATION, normalize_bangla, _BN_DENIED
from ..text import BENGALI

# English spellings people and translators still use for renamed districts.
OLD_NAMES = {"chittagong": "Chattogram", "comilla": "Cumilla", "barisal": "Barishal", "jessore": "Jashore", "bogra": "Bogura",
             "laxmipur": "Lakshmipur", "chapai nawabganj": "Chapainawabganj", "maulvibazar": "Moulvibazar"}
MAX_PLAYED_BACK = 3
FUZZY = 0.8


def _rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


# "@pain(head)" in the CSV: the body part close to a pain word, in either order
# ("my head has been aching", "a lot of pain in my head"), without crossing into the next complaint.
_PAIN = r"(?:pain\w*|ach(?:e|es|ing|y)|hurt(?:s|ing)?|sore|cramp\w*|burning|throb\w*|discomfort|tender|stiff)"
_SAME_COMPLAINT = r"(?:(?!(?:and|but|or|no|not)\b)\w+\W+){0,5}?"


def _with_pain(pattern: str) -> str:
    near = lambda m: (rf"(?:\b(?:{m.group(1)})\b\W+{_SAME_COMPLAINT}{_PAIN}\b|\b{_PAIN}\W+{_SAME_COMPLAINT}(?:{m.group(1)})\b)")
    return re.sub(r"@pain\(([^()]*)\)", near, pattern)


class Symptoms:
    """What the caller can be heard to say. Rows marked general ("a stomach problem") are only
    used when nothing specific matched, so an unusual wording is read back instead of rejected."""

    def __init__(self, data_dir: Path):
        self.items = {}
        for row in _rows(data_dir / "call_symptoms.csv"):
            self.items[row["symptom_id"]] = {**row, "bn": re.compile(normalize_bangla(row["words_bn"])),
                                             "en": re.compile(_with_pain(row["words_en"]), re.IGNORECASE)}

    def match(self, bangla: str, english: str) -> list[str]:
        """Symptoms the caller named and did not deny, in the order they were said. Specific
        before general; the caller's own Bangla before the translation."""
        bangla = normalize_bangla(bangla)
        for general in ("", "yes"):
            for language, text in (("bn", bangla), ("en", english)):
                if found := self._find(language, text, general):
                    return found
        return []

    def _find(self, language, text, general) -> list[str]:
        found = {}
        for name, item in self.items.items():
            if item["general"] != general or not text:
                continue
            for m in item[language].finditer(text):
                denied = _BN_DENIED.search(text[m.end():m.end() + 60]) if language == "bn" else \
                    NEGATION.search(text[max(0, m.start() - 80):m.start()])
                if not denied:
                    found.setdefault(name, m.start())
        return sorted(found, key=found.get)[:MAX_PLAYED_BACK if not general else 1]

    def english(self, ids) -> str:
        return "I have " + " and ".join(self.items[i]["name_en"] for i in ids) + "."


class Questions:
    def __init__(self, data_dir: Path):
        self.items = {row["question_id"]: row for row in _rows(data_dir / "followup_questions.csv")}

    def candidates(self, state) -> list[dict]:
        """Unasked questions that separate the top two specialties, best keyword match first."""
        if not state.scores or len(state.scores) < 2:
            return []
        pair, asked = {state.scores[0][0], state.scores[1][0]}, {f["id"] for f in state.followups}
        words = set(re.findall(r"[a-z]+", state.english.lower())) | {w.lower() for w in state.key_words}
        rows = [q for q in self.items.values() if {q["specialty_yes"], q["specialty_no"]} == pair and q["question_id"] not in asked]
        return sorted(rows, key=lambda q: -len(words & set(q["keywords"].split(";"))))


class Places:
    """Turns "মিরপুরে থাকি" or "Sirajganj" into coordinates: Dhaka areas first, then districts."""

    def __init__(self, data_dir: Path):
        self.areas, self.districts = {}, {}
        for row in _rows(data_dir / "bd_districts.csv"):
            self._add(self.districts, row["name_en"], row["name_bn"], row)
        for row in _rows(data_dir / "demo_areas.csv"):
            self._add(self.areas, row["name_en"], row["name_bn"], row)
        self.area_bn = {**{p["name_en"]: p["name_bn"] for p in self.areas.values()}, **AREA_BN}

    @staticmethod
    def _add(table, name_en, name_bn, row):
        table[name_en] = {"name_en": name_en, "name_bn": name_bn, "latitude": float(row["latitude"]), "longitude": float(row["longitude"])}

    def add_doctor_areas(self, doctors):
        """Areas that have chambers but are missing from the area list (Wari, Banasree, ...)."""
        for doctor in doctors:
            name = doctor["area"]
            if name not in self.areas:
                self._add(self.areas, name, AREA_BN.get(name, name), doctor)

    def find(self, bangla: str = "", english: str = "") -> dict | None:
        bangla, english = normalize_bangla(bangla), english.lower()
        for old, new in OLD_NAMES.items():
            english = english.replace(old, new.lower())
        for table in (self.areas, self.districts):
            places = sorted(table.values(), key=lambda p: -len(p["name_bn"]))
            for place in places:
                if re.search(r"(?<!\S)" + re.escape(normalize_bangla(place["name_bn"])), bangla) or \
                        re.search(rf"\b{re.escape(place['name_en'].lower())}(?!\w)", english):
                    return dict(place)
        # Speech recognition misspells names: accept one very close word.
        words = [w.strip(",।.!?") for w in f"{bangla} {english}".split()]
        for table in (self.areas, self.districts):
            names = {}
            for place in table.values():
                names[normalize_bangla(place["name_bn"])] = names[place["name_en"].lower()] = place
            for word in words:
                if len(word) >= 4 and (close := difflib.get_close_matches(word, names, 1, FUZZY)):
                    return dict(names[close[0]])
        return None


def specialist_scores(prediction: dict) -> list:
    """[[specialty, score], ...] from a classifier result, best first, without the emergency class.

    The emergency class is dropped, not renormalised: when the model leans to it, the
    specialists score low and the agent hands over instead of guessing."""
    scores = {}
    for row in (prediction.get("predictions") or []) + (prediction.get("display_scores") or []):
        if row["specialty"] != EMERGENCY_LABEL:
            scores[row["specialty"]] = float(row["score"])
    return [[name, round(score, 4)] for name, score in sorted(scores.items(), key=lambda s: -s[1])]


def average_scores(results: list) -> list:
    totals = {}
    for scores in results:
        for name, score in scores:
            totals[name] = totals.get(name, 0.0) + score / len(results)
    return [[name, round(score, 4)] for name, score in sorted(totals.items(), key=lambda s: -s[1])]


def has_bangla(text: str) -> bool:
    return bool(BENGALI.search(text))
