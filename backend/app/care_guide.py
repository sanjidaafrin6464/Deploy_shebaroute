"""Cited Bangla care guide: retrieval-augmented generation (RAG) from trusted public health sources.

Pipeline (input -> processing -> output):
1. Retrieve: BM25 search of the patient's confirmed English text over a curated knowledge
   base (backend/data/care_guide/knowledge_base.json), boosted for topics that match the
   specialty ShebaRoute suggested. Negated symptoms ("no fever") are ignored.
2. Generate: an LLM (any OpenAI-compatible chat endpoint, CARE_GUIDE_LLM_* env vars) writes
   the guide in English and Bangla from the retrieved passages only.
3. Verify: every sentence must cite a retrieved passage, draw most of its words from it,
   contain no medicine dose and name no disease or condition (ShebaRoute suggests a
   specialist; it does not diagnose). Anything else is dropped.
If nothing relevant is retrieved, or the LLM is not configured or fails, no guide is shown.
The knowledge-base passages are never shown to patients directly.
"""
from __future__ import annotations

import json
import logging
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .labels import public_label

logger = logging.getLogger(__name__)

KB_PATH = Path(__file__).resolve().parents[1] / "data" / "care_guide" / "knowledge_base.json"

SECTIONS = (
    ("warning", "Get care now if", "এখনই চিকিৎসা নিন যদি"),
    ("self_care", "While you wait", "অপেক্ষার সময় যা করবেন"),
    ("avoid", "Avoid", "যা করবেন না"),
    ("ask", "Tell or ask your doctor", "ডাক্তারকে যা বলবেন বা জিজ্ঞেস করবেন"),
)
SECTION_KEYS = tuple(key for key, _, _ in SECTIONS)
MAX_ITEMS_PER_SECTION = 3
MAX_TOPICS = 2
# A topic must reach this BM25 score (after the specialty boost) to be used at all.
MIN_TOPIC_SCORE = 5.0
# A second topic is added only if it scores at least this share of the first.
SECOND_TOPIC_RATIO = 0.6
SPECIALTY_BOOST = 1.5
# Topics outside the suggested specialty need clearly stronger word evidence.
OFF_SPECIALTY = 0.5

NOTICE_EN = ("General guidance from public health sources, matched to what you described. "
             "It is not a diagnosis and does not replace a doctor.")
NOTICE_BN = ("আপনার বর্ণনার সাথে মিলিয়ে জনস্বাস্থ্য উৎস থেকে নেওয়া সাধারণ পরামর্শ। "
             "এটি রোগ নির্ণয় নয় এবং ডাক্তারের বিকল্প নয়।")

# ShebaRoute does not diagnose, so the guide never names a disease or condition, unless the
# patient used that word themselves ("I have diabetes"). English and Bangla.
CONDITION_TERMS_EN = (
    "dengue", "heart attack", "stroke", "hypertension", "high blood pressure", "diabetes", "diabetic", "asthma",
    "copd", "pulmonary disease", "tuberculosis", "tb", "depression", "depressive", "anxiety disorder", "panic disorder",
    "epilepsy", "epileptic", "migraine", "cancer", "tumour", "tumor", "cataract", "glaucoma", "retinopathy",
    "hearing loss", "deafness", "sciatica", "arthritis", "rheumatoid", "diarrhoeal disease", "cholera", "scabies",
    "hepatitis", "jaundice", "dementia", "alzheimer", "parkinson", "heatstroke", "heat stroke", "envenoming",
    "urinary tract infection", "uti", "kidney infection", "cystitis", "sepsis", "infection",
    "acne", "vitiligo", "eczema", "melanoma", "sinusitis", "tonsillitis", "laryngitis", "anaphylaxis", "concussion",
    "hyperthyroidism", "hypothyroidism", "goitre", "polycystic", "pcos", "pmos", "gallstone", "psychosis", "schizophrenia",
    "obsessive compulsive", "ocd", "neuropathy", "conjunctivitis", "heart failure",
)
CONDITION_TERMS_BN = (
    "ডেঙ্গু", "হার্ট অ্যাটাক", "স্ট্রোক", "উচ্চ রক্তচাপ", "ডায়াবেটিস", "অ্যাজমা", "হাঁপানি", "সিওপিডি", "যক্ষ্মা", "টিবি",
    "বিষণ্ণতা", "ডিপ্রেশন", "মৃগী", "মাইগ্রেন", "ক্যানসার", "ক্যান্সার", "টিউমার", "ছানি", "গ্লুকোমা", "বাত", "আর্থ্রাইটিস",
    "স্ক্যাবিস", "খোসপাঁচড়া", "হেপাটাইটিস", "জন্ডিস", "ডিমেনশিয়া", "পারকিনসন", "হিটস্ট্রোক", "সংক্রমণ", "কলেরা",
    "একজিমা", "শ্বেতী", "ভিটিলিগো", "সাইনোসাইটিস", "টনসিলাইটিস", "কনজাংটিভাইটিস", "হার্ট ফেইলিউর", "পিত্তথলির পাথর",
)
CONDITION_EN = re.compile(r"\b(?:" + "|".join(re.escape(t) for t in CONDITION_TERMS_EN) + r")s?\b", re.IGNORECASE)
# Short words must not match inside longer ones (বাত inside বাতাস "air"); longer terms may take
# Bangla suffixes (ডেঙ্গুর), so only these get the check.
_BN_WHOLE_WORD = {"বাত", "টিবি", "ছানি"}
CONDITION_BN = re.compile("|".join(re.escape(t) + ("(?![\u0980-\u09FF])" if t in _BN_WHOLE_WORD else "")
                                   for t in CONDITION_TERMS_BN))


def names_condition(en: str, bn: str, patient_text: str) -> bool:
    """True if the sentence names a condition that the patient did not mention themselves."""
    said = {m.group(0).lower().rstrip("s") for m in CONDITION_EN.finditer(patient_text)}
    if any(m.group(0).lower().rstrip("s") not in said for m in CONDITION_EN.finditer(en)):
        return True
    # A Bangla condition word is allowed only if its English sentence names one the patient said.
    return bool(CONDITION_BN.search(bn)) and not (said and CONDITION_EN.search(en))


# Doses, frequencies and pill counts are never shown, whatever the source or model says.
DOSE = re.compile(
    r"\b\d+(?:\.\d+)?\s?(?:mg|mcg|µg|ml|g|iu|units?)\b"
    r"|\b(?:once|twice|thrice|\d+\s*times)\s+(?:a|per|each)\s+day\b"
    r"|\bevery\s+\d+\s*hours?\b"
    r"|\b\d+\s*(?:tablets?|pills?|capsules?|drops?)\b",
    re.IGNORECASE)

STOPWORDS = frozenset("""
a an the i me my mine we our you your he she his her it its they them their is am are was were be been being
have has had do does did and or but if so of to in on at by for from with as since when while after before
this that these those there here very really also just too can could would should will shall may might all any
some much many more most every ago now then than feel feels feeling felt get gets got getting keep keeps
day days week weeks month months year years time times past last few lot little bit like such
doctor doctors care ask tell help immediately sign signs symptom symptoms someone something thing things
""".split())
NEGATIONS = frozenset("no not never without denies deny dont don't doesnt doesn't didnt didn't havent haven't hasnt hasn't nor".split())
NEGATION_SCOPE = 3
# A negation stops at these words and at punctuation: "no fever but itchy skin" keeps "itchy".
SCOPE_ENDS = frozenset("but however though although yet except".split())
# Too common to stand alone as evidence for a topic.
GENERIC_TERMS = frozenset("""pain ache hurt sore low high problem early find night one side body lower upper swell
skin eye heart blood back pressure attack sudden leg arm face hand feet foot neck head colour color dry""".split())

# Multi-word symptoms that contain a negation word, or that read better as one term.
# Applied to queries and documents alike, before negation handling.
PHRASES = (
    (r"\b(?:no|lost|loss of|losing)\s+interest\b", " nointerest "),
    (r"\bno\s+energy\b", " noenergy "),
    (r"\b(?:no|loss of|lost)\s+appetite\b", " noappetite "),
    (r"\b(?:can'?t|cannot|can not|unable to)\s+sleep\b", " insomnia "),
    (r"\b(?:can'?t|cannot|can not|unable to)\s+hear\b", " hearingloss "),
    (r"\bhard of hearing\b|\bhearing loss\b", " hearingloss "),
    (r"\b(?:can'?t|cannot|can not|unable to)\s+(?:see|read)\b", " visionloss "),
    (r"\b(?:can'?t|cannot|can not|unable to)\s+breathe?\b", " breath "),
    (r"\bshort(?:ness)?\s+of\s+breath\b", " breath "),
    (r"\bloose\s+(?:motions?|stools?)\b", " diarrhoea "),
    (r"\bnight\s+sweats?\b|\bsweating at night\b", " nightsweat "),
    (r"\bweight\s+loss\b|\blos(?:e|ing|t)\s+(?:a\s+lot\s+of\s+|some\s+|much\s+)?weight\b", " weightloss "),
    (r"\bblurr?(?:ed|y)\s+(?:vision|eyesight)\b", " blurvision "),
    (r"\bpain(?:ful)?\s+(?:when\s+)?(?:urinating|peeing|pee|passing urine)\b|\bburning\s+(?:when\s+(?:i\s+)?)?(?:urinating|urinate|peeing|pee|urine)\b", " dysuria "),
    (r"\bsnake\s?bite\b|\bbitten by a snake\b|\bsnake\s+(?:has\s+)?bit(?:ten)?\b", " snakebite "),
    (r"\bthrow(?:ing)?\s+up\b|\bthrew up\b", " vomit "),
    (r"\b(?:had|has|having|get|gets)\s+(?:a\s+)?fits?\b|\bfits\b", " seizure "),
    # "BP" and "my pressure is high" (Bangladeshi patients often say প্রেশার for blood pressure).
    (r"\bblood\s+pressure\b|\bhypertension\b|\bb\.?p\b|\bhigh\s+pressure\b"
     r"|\bpressure\s+(?:is|was|has\s+been|goes|went|gets|keeps|stays|reading|readings)?\s*(?:very\s+|too\s+|so\s+)?(?:high|up|raised)\b",
     " bloodpressure "),
    (r"\b(?:chest\s+(?:pain|discomfort|pressure|tightness|heaviness)|(?:pain|pressure|tightness|heaviness)\s+in\s+(?:my|the)\s+chest)\b", " chestpain "),
    (r"\bheart\s+(?:is\s+)?(?:rac(?:es|ing)|pounding|beating fast)\b|\bpalpitations?\b|\birregular\s+heartbeat\b", " palpitation "),
    (r"\b(?:lower\s+)?back\s*(?:pain|ache)\b|\bpain\s+in\s+(?:my|the)\s+(?:lower\s+)?back\b", " backpain "),
    (r"\bjoint\s+(?:pain|swelling|stiffness)\b|\b(?:swollen|stiff|painful)\s+joints?\b", " jointpain "),
    (r"\bear\s*(?:ache|pain)\b|\bpain\s+in\s+(?:my|the)\s+ears?\b", " earpain "),
    (r"\bpain\s+behind\s+(?:my|the)\s+eyes?\b", " eyepain "),
    (r"\bblood\s+in\s+(?:my\s+|the\s+)?(?:urine|pee)\b", " haematuria "),
    (r"\bblood\s+in\s+(?:my\s+|the\s+)?(?:stool|poo|poop)\b|\bblood\s+when\s+i\s+pass\s+stool\b", " bloodystool "),
    (r"\bcough(?:ing|ed)?\s+(?:up\s+)?blood\b", " haemoptysis "),
)
PHRASES = tuple((re.compile(pattern, re.IGNORECASE), repl) for pattern, repl in PHRASES)

# Single-word synonyms mapped to one canonical term (after phrases, before stemming).
SYNONYMS = {
    "diarrhea": "diarrhoea", "tummy": "abdomen", "stomach": "abdomen", "belly": "abdomen", "abdominal": "abdomen",
    "pee": "urine", "peeing": "urine", "urinating": "urine", "urination": "urine", "urinate": "urine",
    "breathless": "breath", "breathlessness": "breath", "breathing": "breath", "breathe": "breath",
    "vomiting": "vomit", "vomited": "vomit", "vomits": "vomit",
    "itchy": "itch", "itching": "itch", "itches": "itch",
    "dizziness": "dizzy", "lightheaded": "dizzy", "giddy": "dizzy",
    "tiredness": "tired", "fatigue": "tired", "fatigued": "tired", "exhausted": "tired", "exhaustion": "tired",
    "depressed": "depression", "sadness": "sad", "unhappy": "sad",
    "convulsion": "seizure", "convulsions": "seizure", "seizures": "seizure",
    "migraines": "migraine", "headaches": "headache",
    "feverish": "fever", "temperature": "fever",
    "joints": "joint", "swollen": "swell", "swelling": "swell",
    "burning": "burnsensation", "burnt": "burn", "burned": "burn", "scald": "burn", "scalded": "burn",
    "tumor": "tumour", "lump": "lump", "lumps": "lump",
    "eyesight": "vision", "eyes": "eye", "ears": "ear",
    "wheezing": "wheeze", "wheezy": "wheeze",
    "coughing": "cough", "coughs": "cough",
    "tremble": "shake", "trembling": "shake", "shaking": "shake", "shaky": "shake", "shakes": "shake",
}
# How phrase terms are shown back to the patient as "matched words".
DISPLAY = {"nointerest": "no interest", "noenergy": "no energy", "noappetite": "no appetite", "insomnia": "can't sleep",
           "hearingloss": "hearing loss", "visionloss": "can't see", "nightsweat": "night sweats", "weightloss": "weight loss",
           "blurvision": "blurred vision", "dysuria": "burning when peeing", "snakebite": "snakebite",
           "bloodpressure": "blood pressure", "chestpain": "chest pain", "palpitation": "racing heart", "backpain": "back pain",
           "jointpain": "joint pain", "earpain": "ear pain", "eyepain": "pain behind the eyes", "haematuria": "blood in urine",
           "bloodystool": "blood in stool", "haemoptysis": "coughing blood"}
WORD = re.compile(r"[a-z]+(?:'[a-z]+)?|[.,;:!?]")


def _stem(word: str) -> str:
    if len(word) > 5 and word.endswith("ing"):
        return word[:-3]
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith("ed"):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def tokenize(text: str, keep_original: bool = False):
    """Normalized content terms. Words within a few words after a negation are dropped."""
    text = " " + text.lower().replace("’", "'") + " "
    for pattern, repl in PHRASES:
        text = pattern.sub(repl, text)
    terms, originals, skip = [], [], 0
    for raw in WORD.findall(text):
        if not raw[0].isalpha() or raw in SCOPE_ENDS:
            skip = 0
            continue
        if raw in NEGATIONS:
            skip = NEGATION_SCOPE
            continue
        if raw in STOPWORDS:
            continue
        if skip:
            skip -= 1
            continue
        term = SYNONYMS[raw] if raw in SYNONYMS else _stem(raw)
        if len(term) < 3:
            continue
        terms.append(term)
        originals.append(DISPLAY.get(raw, raw))
    return (terms, originals) if keep_original else terms


@dataclass
class Topic:
    id: str
    title_en: str
    title_bn: str
    source: str
    specialties: list
    symptoms: str
    passages: list
    anchors: str = ""
    terms: Counter = field(default_factory=Counter)
    symptom_terms: frozenset = frozenset()
    title_terms: frozenset = frozenset()
    anchor_sets: tuple = ()


class KnowledgeBase:
    def __init__(self, path: Path = KB_PATH):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        self.version = data.get("version", "")
        self.sources = data["sources"]
        self.topics = []
        for raw in data["topics"]:
            topic = Topic(**{k: raw[k] for k in ("id", "title_en", "title_bn", "source", "specialties", "symptoms", "passages")},
                          anchors=raw.get("anchors", ""))
            if topic.source not in self.sources:
                raise ValueError(f"Topic {topic.id} cites an unknown source {topic.source}.")
            for index, passage in enumerate(topic.passages):
                if passage["section"] not in SECTION_KEYS or not passage["en"].strip() or not passage["bn"].strip():
                    raise ValueError(f"Passage {topic.id}#{index} needs a known section and both languages.")
                if DOSE.search(passage["en"]):
                    raise ValueError(f"Passage {topic.id}#{index} contains a dose; doses are never shown.")
                passage["id"] = f"{topic.id}#{index}"
                passage["terms"] = frozenset(tokenize(passage["en"]))
            symptom_terms = tokenize(topic.symptoms)
            # Field weights: symptom keywords count most, then the title, then passage text.
            topic.terms = Counter(symptom_terms * 3 + tokenize(topic.title_en) * 2
                                  + [t for p in topic.passages for t in tokenize(p["en"])])
            topic.symptom_terms = frozenset(symptom_terms)
            topic.title_terms = frozenset(tokenize(topic.title_en)) - GENERIC_TERMS
            # Anchors: phrases specific enough to count as evidence on their own ("chest pain",
            # "yellow eyes"). Every word of an anchor must appear in the description.
            topic.anchor_sets = tuple(frozenset(tokenize(a)) for a in topic.anchors.split(",") if tokenize(a))
            topic.symptom_terms = topic.symptom_terms.union(*topic.anchor_sets)
            self.topics.append(topic)
        self.specialties = sorted({s for t in self.topics for s in t.specialties})
        self._bm25_setup()

    def _bm25_setup(self, k1: float = 1.2, b: float = 0.75):
        self.k1, self.b = k1, b
        self.avg_len = sum(sum(t.terms.values()) for t in self.topics) / len(self.topics)
        frequency = Counter(term for t in self.topics for term in t.terms)
        n = len(self.topics)
        self.idf = {term: math.log(1 + (n - df + 0.5) / (df + 0.5)) for term, df in frequency.items()}

    def bm25(self, query_terms, topic: Topic) -> float:
        length = sum(topic.terms.values())
        score = 0.0
        for term in set(query_terms):
            tf = topic.terms.get(term, 0)
            if tf:
                score += self.idf[term] * tf * (self.k1 + 1) / (tf + self.k1 * (1 - self.b + self.b * length / self.avg_len))
        return score


@dataclass
class Retrieved:
    topic: Topic
    score: float
    lexical: float
    matched: list


class Retriever:
    def __init__(self, kb: KnowledgeBase):
        self.kb = kb

    def search(self, text: str, specialty: str | None = None):
        specialty = public_label(specialty)
        terms, originals = tokenize(text, keep_original=True)
        ranked = []
        for topic in self.kb.topics:
            lexical = self.kb.bm25(terms, topic)
            # Lexical evidence is required: a specialty match alone never pulls in a topic.
            matched_terms = [t for t in dict.fromkeys(terms) if t in topic.symptom_terms]
            # Evidence: two different specific symptom terms, or one anchor term ("chest pain",
            # "dengue"). A single common word such as "knee" or "night" is not enough.
            specific = [t for t in matched_terms if t not in GENERIC_TERMS]
            query = set(terms)
            if len(specific) < 2 and not any(anchor <= query for anchor in topic.anchor_sets):
                continue
            if specialty:
                score = lexical * (SPECIALTY_BOOST if specialty in topic.specialties else OFF_SPECIALTY)
            else:
                score = lexical
            words = [o for t, o in zip(terms, originals) if t in matched_terms and t not in GENERIC_TERMS]
            ranked.append(Retrieved(topic, score, lexical, list(dict.fromkeys(words))))
        ranked.sort(key=lambda r: -r.score)
        chosen = [r for r in ranked if r.score >= MIN_TOPIC_SCORE][:MAX_TOPICS]
        if len(chosen) == 2 and chosen[1].score < SECOND_TOPIC_RATIO * chosen[0].score:
            chosen = chosen[:1]
        return chosen, terms


class LLMWriter:
    """The generation step: an OpenAI-compatible chat model writes the guide from retrieved passages.

    It may only rephrase and combine. Every sentence must cite passage ids it was given,
    must not contain doses or name a condition, and most of its words must come from the
    cited passages or the patient's own description. Anything else is dropped.
    """
    name = "llm"
    MIN_SUPPORT = 0.6

    def __init__(self, url: str, key: str, model: str, timeout: float = 25.0):
        self.url, self.key, self.model, self.timeout = url, key, model, timeout

    def _prompt(self, text, retrieved):
        lines = []
        for hit in retrieved:
            for passage in hit.topic.passages:
                lines.append(f"[{passage['id']}] ({passage['section']}) {passage['en']}")
        return (
            "You write a short care guide for a patient in Bangladesh, in plain English and natural Bangla.\n"
            "Use ONLY the numbered passages below. Do not add any medical fact that is not in them.\n"
            "Never give medicine doses, frequencies or pill counts.\n"
            "Do not diagnose. NEVER name any disease or condition (for example dengue, diabetes, stroke, heart attack, asthma, "
            "tuberculosis, cancer, hepatitis, infection) in English or Bangla, even though the passages do, unless the patient "
            "used that word. Describe only the signs to watch for and the actions to take, e.g. 'If the fever goes down but ...'.\n"
            "Pick the passages that fit this patient and rephrase them simply, mentioning the patient's own symptoms where it helps.\n"
            f"Sections: {', '.join(SECTION_KEYS)} (warning = when to get care now; self_care = what to do while waiting; "
            "avoid = what not to do; ask = what to tell or ask the doctor). At most 3 items per section.\n"
            'Reply with JSON only: {"sections": {"warning": [{"en": "...", "bn": "...", "cite": ["passage-id"]}], ...}}\n\n'
            f"Patient's description: {text}\n\nPassages:\n" + "\n".join(lines))

    def _call(self, prompt):
        import httpx
        reply = httpx.post(self.url, timeout=self.timeout, headers={"Authorization": f"Bearer {self.key}"}, json={
            "model": self.model, "temperature": 0.2, "response_format": {"type": "json_object"},
            "messages": [{"role": "user", "content": prompt}]})
        reply.raise_for_status()
        content = reply.json()["choices"][0]["message"]["content"]
        return json.loads(content[content.find("{"):content.rfind("}") + 1])

    def validate(self, raw, text, retrieved):
        """Keep only cited, dose-free, well-supported sentences."""
        passages = {p["id"]: (p, hit.topic.source) for hit in retrieved for p in hit.topic.passages}
        allowed_extra = set(tokenize(text))
        out = {}
        for key in SECTION_KEYS:
            kept = []
            for item in (raw.get("sections", {}).get(key) or [])[:MAX_ITEMS_PER_SECTION]:
                if not isinstance(item, dict):
                    continue
                en, bn = str(item.get("en", "")).strip(), str(item.get("bn", "")).strip()
                cites = [c for c in item.get("cite", []) if c in passages] if isinstance(item.get("cite"), list) else []
                if not en or not bn or not cites or DOSE.search(en) or DOSE.search(bn):
                    continue
                if names_condition(en, bn, text):
                    continue
                words = set(tokenize(en))
                support = set().union(*(passages[c][0]["terms"] for c in cites)) | allowed_extra
                if words and len(words & support) / len(words) < self.MIN_SUPPORT:
                    continue
                kept.append({"en": en, "bn": bn, "passages": cites, "sources": list(dict.fromkeys(passages[c][1] for c in cites))})
            out[key] = kept
        return out

    def write(self, text, query_terms, retrieved, kb):
        return self.validate(self._call(self._prompt(text, retrieved)), text, retrieved)


class CareGuide:
    def __init__(self, kb: KnowledgeBase | None = None, llm: LLMWriter | None = None):
        self.kb = kb or KnowledgeBase()
        self.retriever = Retriever(self.kb)
        self.llm = llm

    @classmethod
    def from_settings(cls, settings):
        llm = None
        if getattr(settings, "care_guide_llm_url", "") and getattr(settings, "care_guide_llm_key", ""):
            llm = LLMWriter(settings.care_guide_llm_url, settings.care_guide_llm_key, settings.care_guide_llm_model or "openai/gpt-oss-120b")
        return cls(llm=llm)

    def health(self):
        return {"status": "ready" if self.llm else "not_configured", "topics": len(self.kb.topics),
                "sources": len(self.kb.sources), "writer": "llm" if self.llm else None,
                "knowledge_base_version": self.kb.version}

    def build(self, text: str, specialty: str | None = None, urgency: str | None = None) -> dict:
        retrieved, terms = self.retriever.search(text, specialty)
        base = {"specialty": specialty, "notice_en": NOTICE_EN, "notice_bn": NOTICE_BN,
                "emergency_first": urgency == "urgent", "topics": [{"id": h.topic.id, "score": round(h.score, 2)} for h in retrieved],
                "retrieval": {"method": "bm25+specialty_boost",
                              "matched_words": list(dict.fromkeys(w for h in retrieved for w in h.matched))}}
        if not retrieved:
            return {**base, "status": "no_guidance", "mode": None, "sections": [], "sources": [],
                    "message_en": "We couldn't find guidance from our trusted sources that matches your description. Please ask your doctor.",
                    "message_bn": "আপনার বর্ণনার সাথে মেলে এমন পরামর্শ আমাদের নির্ভরযোগ্য উৎসে পাওয়া যায়নি। অনুগ্রহ করে ডাক্তারকে জিজ্ঞেস করুন।"}
        sections = None
        if self.llm is not None:
            try:
                sections = self.llm.write(text, terms, retrieved, self.kb)
            except Exception:  # Network, quota or format problems: no guide, never a broken page.
                logger.warning("Care guide LLM call failed.", exc_info=True)
        if not sections or not any(sections.values()):
            return {**base, "status": "unavailable", "mode": None, "sections": [], "sources": [],
                    "message_en": "The care guide isn't available right now. Please follow your doctor's advice.",
                    "message_bn": "এই মুহূর্তে যত্নের নির্দেশিকা পাওয়া যাচ্ছে না। অনুগ্রহ করে ডাক্তারের পরামর্শ মেনে চলুন।"}
        return {**base, "status": "ok", "mode": "llm", **self._cite(sections)}

    def _cite(self, sections):
        numbers, sources = {}, []

        def number(source_id):
            if source_id not in numbers:
                numbers[source_id] = len(numbers) + 1
                src = self.kb.sources[source_id]
                # The source title often names a condition, so patients see the publisher, not the title.
                sources.append({"n": numbers[source_id], "id": source_id, "publisher": src["publisher"],
                                "date": src["date"], "url": src["url"],
                                "label_en": "Public health fact sheet" if "WHO" in src["publisher"] or "World Health" in src["publisher"] else "Patient health page",
                                "label_bn": "জনস্বাস্থ্য তথ্যপত্র" if "WHO" in src["publisher"] or "World Health" in src["publisher"] else "রোগীদের স্বাস্থ্য তথ্য"})
            return numbers[source_id]

        out = []
        for key, title_en, title_bn in SECTIONS:
            items = [{"text_en": i["en"], "text_bn": i["bn"], "citations": [number(s) for s in i["sources"]],
                      "passage_ids": i["passages"]} for i in sections.get(key, [])]
            if items:
                out.append({"key": key, "title_en": title_en, "title_bn": title_bn, "items": items})
        return {"sections": out, "sources": sources}
