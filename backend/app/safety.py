"""Rule-based urgent-symptom check and the final specialty recommendation.

The rules run on the confirmed English text, before anyone reads the model's
scores, so a serious symptom is always flagged even when the model is unsure.
Each rule is a plain, readable pattern that can be explained to a patient.
"""
import re
import unicodedata
from dataclasses import dataclass

EMERGENCY_LABEL = "Emergency Medicine"
EMERGENCY_NUMBER = "999"
# Two specialties count as a "close call" when their scores are this near.
CLOSE_CALL_MARGIN = 0.15
# A second specialty is only shown when the model gives it at least this score.
SECOND_CHOICE_MIN_SCORE = 0.15
# The model's answer counts as clear when its #1 is a real specialist (not Emergency
# Medicine) with at least this score. A clear answer stays first even when an urgent
# rule fires: the rule then raises the alarm and adds its specialty second, instead of
# replacing what the model said.
MODEL_CLEAR_SCORE = 0.30

# Words that may stand between a negation and the symptom it denies ("do not have any chest pain").
# Anything else in between ("I do not have fever, chest pain since morning") means the
# symptom is NOT denied: when in doubt, the alert is raised.
_FILLER = (r"(?:have|has|had|having|get|getting|got|feel|feeling|felt|experience|experiencing|experienced|suffer|suffering|"
           r"from|any|a|an|the|my|his|her|of|in|signs?|history|really|longer|more|been|severe|sudden|real|"
           r"drink|drank|take|took|eat|ate)")
# A list the patient denies as a whole: "no fever, cough or chest pain".
_DENIED_LIST = (r"(?:(?!(?:i|my|he|she|his|her|but|and|have|has|am|is|are|since|now|because|with|when)\b)\w+\W+){1,6}"
                r"(?:or|nor)\W+")
NEGATION = re.compile(r"\b(?:no|not|never|without|denies|deny|cannot|[a-z]+n['’]t|dont|doesnt|didnt|havent|hasnt|isnt|cant|wont)\s+(?:" + _FILLER + r"\s+){0,4}"
                      r"(?:" + _DENIED_LIST + r"(?:" + _FILLER + r"\s+){0,3})?$", re.IGNORECASE)


@dataclass(frozen=True)
class UrgentRule:
    reason: str
    pattern: re.Pattern
    specialty: str


def _rule(reason, pattern, specialty):
    return UrgentRule(reason, re.compile(pattern, re.IGNORECASE), specialty)


RULES = (
    _rule("Chest pain or pressure can be a heart emergency.",
          r"\bchest\W+(\w+\W+){0,3}?(pain|hurts?|hurting|ache|aching|tight\w*|pressure|heavy|heaviness|discomfort|squeez\w*|burn\w*)"
          r"|\b(pain|ache|tight\w*|pressure|heaviness|discomfort|burning)\W+(\w+\W+){0,3}?chest\b",
          "Cardiology"),
    _rule("Trouble breathing needs urgent care.",
          r"\b(can'?t|cannot|unable to|hard to|difficult\w* (in )?|trouble|struggling to)\W*(\w+\W+){0,1}?breath\w*"
          r"|\bshort(ness)? of breath|\bbreathless\w*|\bgasping\b",
          "Pulmonology"),
    _rule("Sudden weakness, numbness, face drooping or slurred speech can be a stroke.",
          r"\b(face|mouth|lip)\W+(\w+\W+){0,2}?droop\w*|\bslurred\b|\bslurring\b"
          r"|\b(one|left|right) side\W+(\w+\W+){0,4}?(weak\w*|numb\w*|paraly\w*)"
          r"|\b(weak\w*|numb\w*|paraly\w*)\W+(\w+\W+){0,4}?(one|left|right) side"
          r"|\b(sudden|worst)\W+(\w+\W+){0,2}?headache",
          "Neurology"),
    _rule("Fainting, seizures or loss of consciousness need urgent care.",
          r"\b(faint\w*|unconscious\w*|passed out|pass out|blacked out|seizures?|convulsion\w*|fits)\b"
          r"|\b(lost|loss of|losing|lose)\W+consciousness\b|\b(had|has|having|get|gets|got)\W+(a\W+)?fit\b",
          "Neurology"),
    _rule("Vomiting or passing blood needs urgent care.",
          r"\b(vomit\w*|thr[eo]w\w* up)\W+(\w+\W+){0,2}?blood|\bblood\W+(\w+\W+){0,2}?(vomit|stool|poop)|\bblack\W+(\w+\W+){0,1}?stools?",
          "Gastroenterology"),
    _rule("Coughing up blood needs urgent care.",
          r"\bcough\w*\W+(\w+\W+){0,2}?blood|\bblood\W+(\w+\W+){0,2}?(cough|sputum|phlegm)",
          "Pulmonology"),
    _rule("Thoughts of self-harm need help right now.",
          r"\b(suicid\w*|kill (myself|me)|end (my|this) life|self.?harm|hurt myself|want to die)\b",
          "Mental Health"),
    _rule("Swelling after a sting or an allergic reaction can block breathing.",
          r"\b(sting|stung|allerg\w*|anaphyla\w*)\b.*\b(swell\w*|swollen|breath\w*)\b"
          r"|\b(swell\w*|swollen)\b.*\b(sting|stung|allerg\w*)\b",
          EMERGENCY_LABEL),
    _rule("Possible poisoning or overdose needs urgent care.",
          r"\b(poison\w*|overdose\w*|swallowed (pills|medicine|tablets|chemical\w*|bleach)|snake\s?bite)\b"
          r"|\b(dr[aiu]nk|drinking|swallow\w*|ate|consumed|took)\W+(\w+\W+){0,2}?"
          r"(pesticide|insecticide|kerosene|petrol|bleach|acid|phenyl|harpic|detergent|chemicals?|rat (killer|poison))\b"
          r"|\b(took|taken|swallowed|ate)\W+(\w+\W+){0,1}?too many\W+(\w+\W+){0,2}?(pills|tablets|medicines?)\b"
          r"|\b(bitten|bit|bite)\b\W+(\w+\W+){0,3}?(snake|cobra|viper|krait)\b|\b(snake|cobra|viper|krait)\W+(\w+\W+){0,2}?(bit|bitten|bite)\b",
          EMERGENCY_LABEL),
    _rule("A heavy weight on the chest, or arm and jaw pain with sweating, can be a heart emergency.",
          r"\b(weight|stone|brick|rock|elephant|load|something heavy|someone sitting)\W+(\w+\W+){0,2}?(on|in|over)\W+(my|his|her|the)\W+chest\b"
          r"|\bpain\w*\W+(\w+\W+){0,4}?arm\W+(\w+\W+){0,3}?jaw\b|\bpain\w*\W+(\w+\W+){0,4}?jaw\W+(\w+\W+){0,4}?arm\b"
          r"|\bpain\w*\W+(\w+\W+){0,3}?(left arm|jaw)\b.*\bsweat\w*",
          "Cardiology"),
    _rule("Being out of breath needs urgent care.",
          r"\b(out of|running out of|gasp\w* for|no) breath\b|\b(stopped|not) breathing\b", "Pulmonology"),
    _rule("A crooked mouth or suddenly not being able to speak can be a stroke.",
          r"\b(face|mouth|lips?)\W+(\w+\W+){0,3}?(crooked|twisted|lopsided|bent)\b|\b(crooked|twisted|lopsided)\W+(face|mouth)\b"
          r"|\b(can'?t|can ?not|unable to|not able to|could ?n[o']?t)\W+(speak|talk)\b",
          "Neurology"),
    _rule("Heavy bleeding needs urgent care.",
          r"\bbleed\w*\W+(\w+\W+){0,2}?(heavily|badly|a lot|profusely|non.?stop)\b|\b(heavy|severe|uncontrolled|non.?stop)\W+bleeding\b"
          r"|\bbleeding\b.{0,20}\b(won'?t|will not|does not|doesn'?t|not) stop\w*|\b(won'?t|will not|does not|doesn'?t|not) stop bleeding\b"
          r"|\bpregnan\w*\b.*\bbleed\w*|\bbleed\w*\b.*\bpregnan\w*",
          EMERGENCY_LABEL),
    _rule("Someone who does not wake up or respond needs urgent care.",
          r"\b(not|won'?t|will not|can'?t|cannot|hard to|difficult to)\W+(be\W+)?(wak(e|ing|en)|woken)\b(?!\W+(up\W+)?(rested|fresh|early|on time|before|at))"
          r"|\b(not respond\w*|stopped responding|unresponsive|collapsed)\b",
          EMERGENCY_LABEL),
    _rule("A serious burn needs urgent care.",
          r"\b(badly|severely|seriously)\W+burn(t|ed)\b|\bburn(t|ed)\W+(\w+\W+){0,3}?(badly|severely|seriously)\b|\b(severe|serious|bad)\W+burns?\b"
          r"|\bburn(t|ed)\b.{0,30}\b(boiling|hot (water|oil)|fire|acid|flames?)\b"
          r"|\b(boiling|hot|acid)\b(\W+(water|oil|tea|milk))?\W+(\w+\W+)?(fell|spilled|spilt|splashed|poured)\b",
          EMERGENCY_LABEL),
    _rule("A serious accident or fall needs urgent care.",
          r"\b(accident|crash|hit by a (car|bus|truck|motorcycle|cng))\b.*\b(bleed\w*|broken|fractur\w*|injur\w*|unconscious|hit (my|his|her|the) head)\b"
          r"|\b(hit|run over|knocked down) by an? (\w+ )?(car|bus|truck|lorry|train|motor\w*|cng|van)\b|\bfell\W+(\w+\W+){0,3}?(roof|tree|height|building|ladder|balcony)\b",
          EMERGENCY_LABEL),
    _rule("A possible heart attack needs urgent care.",
          r"\b(having|has|had|get\w*|think \w+ is|this is) an? (sudden )?heart attack\b(?!.{0,20}\b(years?|months?|last)\b)|\bcardiac arrest\b"
          r"|\bheart\W+(\w+\W+){0,2}?(hurts?|hurting|pain\w*)\b.*\bsweat\w*"
          r"|\bchest\W+(\w+\W+){0,6}?(crush\w*|squash\w*|ripp\w*|tear\w*|stabb\w*)\b|\b(crushing|stabbing)\W+(\w+\W+){0,4}?chest\b",
          "Cardiology"),
    _rule("Choking, blue lips or not getting air needs urgent care.",
          r"\bchok(e|es|ed|ing)\b|\b(lips?|face)\W+(\w+\W+){0,3}?blue\b|\bblue\W+(lips?|face)\b"
          r"|\b(can'?t|can ?not|unable to)\W+(catch|get|take)\W+(\w+\W+){0,3}?(breath|air)\b|\b(suffocat\w*|drown\w*)\b|\b(hardly|barely)\W+(\w+\W+)?breath\w*|\bthroat\W+(\w+\W+){0,2}?clos(ing|ed)\b",
          "Pulmonology"),
    _rule("Suddenly not being able to move, or sudden confusion, can be a stroke or severe illness.",
          r"\b(sudden\w*)\b.{0,30}\b(can'?t|can ?not|unable to|not able to|stopped)\W+(move|moving|walk\w*|stand\w*|feel|see)\b"
          r"|\b(can'?t|can ?not|unable to|not able to)\W+move\W+(\w+\W+){0,2}?(one side|(left|right) (side|arm|hand|leg))\b"
          r"|\b(sudden\w*|very|suddenly) confused\b|\bconfus\w*\b.*\bfever\b|\bfever\b.*\bconfus\w*|\bparaly[sz]\w*",
          "Neurology"),
    _rule("Blood that keeps coming needs urgent care.",
          r"\b(blood|bleeding)\W+(\w+\W+){0,2}?(pouring|gushing|spurting|everywhere)\b|\b(pouring|gushing|spurting)\W+(\w+\W+){0,2}?blood\b"
          r"|\b(losing|lost)\W+(a lot of|too much|so much|much)\W+blood\b|\b(labou?r|water broke)\b.*\b(bleed\w*|blood)\b|\b(a lot|lots) of (blood|bleeding)\b|\bbleed\w*\b.*\blabou?r\b",
          EMERGENCY_LABEL),
    _rule("Taking too much medicine needs urgent care.",
          r"\b(swallowed|took|taken|ate)\W+(\w+\W+){0,1}?(whole|entire|full|all)\W+(\w+\W+){0,3}?(strips?|bottles?|packs?|box|pills|tablets|medicines?)\b"
          r"|\b(swallowed|took|taken|ate)\W+(\w+\W+){0,1}?(ten|fifteen|twenty|thirty|forty|fifty|[1-9]\d+)\W+(\w+\W+){0,2}?(pills|tablets|capsules)\b|\belectrocut\w*|\b(got|had|suffered|received) an? electric(al)? shock\b(?! like)",
          EMERGENCY_LABEL),
    _rule("Thoughts of ending your life need help right now.",
          r"\b(end(ing)?|take|taking) (my|his|her) (own )?life\b|\b(don'?t|do not) want to live\b|\bno reason to live\b|\bbetter off dead\b",
          "Mental Health"),
)


# ---- The same rules for Bangla words, as spoken or typed --------------------------------
# Bangla puts the negation after the symptom ("বুকে ব্যথা নেই"), so it is checked there. Only a
# plain "is not there" counts: "ব্যথা কমছে না" (it is not getting better) still raises the alert.
_BN_GAP = r"(?:[^\s,।.;]+\s+){0,3}?"
_BN_PAIN = r"(?:ব্যথা|ব্যাথা|বেথা|ব্যাথ্যা|যন্ত্রণা|চাপ|চেপে|জ্বালা|ভার|টান)"
_BN_DENIED = re.compile(
    r"^\S*[\s,]*(?:(?:বা|কিংবা|অথবা)\s+(?:\S+\s+){1,3}?)?(?:(?:এখন|এখনও|আর|কোনো|কোন|তেমন|একদম)\s+)?"
    r"(?:নেই|নাই|ছিল না|ছিলো না|হয়নি|হয় নি|হয় না|হচ্ছে না|করছে না|করে না|খাইনি|খায়নি|কামড়ায়নি)(?=$|[\s,।.!?])")


def normalize_bangla(text: str) -> str:
    """One spelling for letters Unicode can write two ways (য়, ড়, ঢ়), without invisible joiners.

    Speech recognition also writes Bangla words in Hindi letters (माथा) and misspells "pain";
    the two alphabets have the same layout, so letters are moved across one by one."""
    text = re.sub("[\u0900-\u0963]", lambda m: chr(ord(m.group()) + 0x80), text or "")
    text = unicodedata.normalize("NFC", text)
    text = re.sub("(?:ব্যা|ব্য|বে|বৈ|বা)থা", "ব্যথা", text)
    return " ".join(re.sub("[\u200b\u200c\u200d\ufeff]", "", text).split())


_BN_DENIED = re.compile(normalize_bangla(_BN_DENIED.pattern))


def _bn_rule(reason, pattern, specialty):
    return UrgentRule(reason, re.compile(unicodedata.normalize("NFC", pattern)), specialty)


BANGLA_RULES = (
    _bn_rule("Chest pain or pressure can be a heart emergency.",
             rf"বুক(?!\s+(?:কর|দি|দে|হ))(?:ে|ের|টা|টায়)?\s+{_BN_GAP}{_BN_PAIN}|{_BN_PAIN}\S*\s+{_BN_GAP}বুকে|বুক\s+(?:ধরে|চেপে)", "Cardiology"),
    _bn_rule("A possible heart attack needs urgent care.", r"হার্ট\s?(?:অ্যাটাক|এটাক|এ্যাটাক|ফেল)", "Cardiology"),
    _bn_rule("Trouble breathing needs urgent care.",
             r"(?<!বি)শ্বাস\s?কষ্ট|(?<![^\s])(?:শ্বাস|নিঃশ্বাস|নিশ্বাস|দম)\S*\s+(?:\S+\s+){0,2}?(?:কষ্ট|পার\S*\s?না|আটকে|আটকায়|বন্ধ)"
             r"|হাঁপিয়ে|(?:ঠোঁট|মুখ|নখ|শরীর)\S*\s+(?:\S+\s+)?নীল|গলায়\s+(?:\S+\s+){1,2}?(?:আটকে|আটকায়|আটকাইছে)\s+(?:\S+\s+){0,2}?(?:শ্বাস|দম)|(?:পানিতে|পুকুরে|নদীতে)\s+(?:\S+\s+)?ডুব", "Pulmonology"),
    _bn_rule("Sudden weakness, a crooked mouth or trouble speaking can be a stroke.",
             r"(?:মুখ|ঠোঁট)\S*\s+(?:\S+\s+){0,2}?(?:বেঁকে|বেকে|বাইকা|বাঁইকা|বাঁকা|বাকা)|কথা\s+(?:\S+\s+)?(?:জড়িয়ে|জড়ায়ে|জড়াইয়া|আটকে|বলতে\s+পার\S*\s?না)"
             r"|(?:এক|ডান|বাম|বাঁ)\s?(?:পাশ|দিক|পাশে|দিকে)\S*\s+(?:\S+\s+){0,3}?(?:অবশ|অবস|দুর্বল|প্যারালাইসিস)|(?:ডান|বাম|বাঁ|এক)\s+(?:হাত|পা)\S*\s+(?:\S+\s+){0,3}?(?:অবশ|অবস|নাড়াতে\s+পার\S*\s?না)|হঠাৎ\s+(?:\S+\s+){0,4}?(?:অবশ|নাড়াতে\s+পার\S*\s?না|হাঁটতে\s+পার\S*\s?না|চোখে\s+দেখ\S*\s+(?:পার\S*\s?)?না)|স্ট্রোক|প্যারালাইসিস", "Neurology"),
    _bn_rule("Fainting, seizures or loss of consciousness need urgent care.",
             r"অজ্ঞান|অচেতন|জ্ঞান\s+(?:হারি\S+|হারা\S+|নেই|নাই|ফিরছে)|বেহুঁশ|বেহুশ|খিঁচুনি|খিচুনি|ফিট\s+(?:হয়ে|হইয়া|হইছে|হয়েছে|হয়)", "Neurology"),
    _bn_rule("Vomiting or passing blood needs urgent care.",
             r"রক্ত\s?বমি|বমি\S*\s+(?:\S+\s+){0,2}?রক্ত|কালো\s+পায়খানা|(?:পায়খানা|মল)\S*\s+(?:\S+\s+){0,2}?রক্ত", "Gastroenterology"),
    _bn_rule("Coughing up blood needs urgent care.", r"(?:কাশি|কাশ|কফ)\S*\s+(?:\S+\s+){0,2}?রক্ত", "Pulmonology"),
    _bn_rule("Thoughts of self-harm need help right now.",
             r"আত্মহত্যা|মরে\s+যেতে\s+(?:চাই|ইচ্ছ\S+|ইচ্ছা)|মরতে\s+চাই|বাঁচতে\s+(?:চাই\S*\s?না|ইচ্ছ\S*\s+(?:করে|করছে|হয়)\s?না)|নিজেকে\s+শেষ", "Mental Health"),
    _bn_rule("Possible poisoning or a snake bite needs urgent care.",
             r"(?:বিষ(?!য|ণ)|কীটনাশক|কেরোসিন|হারপিক|ফিনাইল|এসিড|অ্যাসিড|ব্লিচ)\S*\s+(?:\S+\s+){0,2}?(?:খেয়ে|খেয়েছ\S+|খাইছ\S+|খাইয়া|খেলাম|গিলে)"
             r"|(?:অনেক|বেশি|অতিরিক্ত)\S*\s+(?:\S+\s+){0,2}?(?:ওষুধ|বড়ি|ট্যাবলেট)\S*\s+(?:খেয়ে|খাইছ|খাইয়া)|(?:ওষুধ|বড়ি|ট্যাবলেট)\S*\s+(?:\S+\s+){0,1}?(?:অনেক\S*|একসাথে|সব\S*)\s+(?:\S+\s+)?(?:খেয়ে\s+(?:ফেল|নিয়ে)|খাইছ|খাইয়া)|(?:কারেন্ট|বিদ্যুৎ|ইলেকট্রিক)\S*\s+(?:\S+\s+)?(?:শক|শট)|বিদ্যুৎস্পৃষ্ট|ইঁদুর\s?মারার\s+(?:\S+\s+)?(?:খেয়ে|খাইছ|খাইয়া)|সাপ\S*\s+(?:\S+\s+){0,3}?(?:কামড়\S*|কামর\S*|ছোবল|কেটেছে|কাটছে|দংশন)",
             EMERGENCY_LABEL),
    _bn_rule("Heavy bleeding needs urgent care.",
             r"(?:অনেক|প্রচুর|খুব|প্রচণ্ড|অতিরিক্ত|বেশি)\s+(?:\S+\s+){0,1}?(?:রক্তক্ষরণ|রক্তপাত|রক্ত\s+(?:যাচ্ছে|যাইতেছে|যায়|পড়ছে|পড়তেছে|পড়ে|ঝরছে|ঝরতেছে|বের))|রক্ত\S*\s+(?:\S+\s+){0,2}?(?:থাম\S*|বন্ধ\s+(?:হচ্ছে|হইতেছে|হয়))\s?না"
             r"|(?:গর্ভবতী|পোয়াতি|প্রেগন্যান্ট|পেটে\s+বাচ্চা|অন্তঃসত্ত্বা).*(?:রক্ত|ব্লিডিং)|রক্ত\S*.*(?:গর্ভবতী|প্রেগন্যান্ট|অন্তঃসত্ত্বা)",
             EMERGENCY_LABEL),
    _bn_rule("Someone who does not wake up or respond needs urgent care.",
             r"(?:জাগছে|জাগে|জাগতেছে|নড়ছে|নড়তেছে|নড়াচড়া\s+(?:করছে|করে|করতেছে))\s?না|ঘুম\s+থেকে\s+(?:উঠছে|উঠে|উঠতেছে)\s?না|সাড়া\s+(?:\S+\s+)?(?:দিচ্ছে|দেয়|নেই|নাই)|নিস্তেজ", EMERGENCY_LABEL),
    _bn_rule("A serious burn, accident or fall needs urgent care.",
             r"(?:হাত|পা|মুখ|শরীর|গা)\S*\s+(?:\S+\s+){0,4}?পুড়ে|আগুনে\s+(?:\S+\s+)?পুড়\S+|(?:অ্যাক্সিডেন্ট|এক্সিডেন্ট|দুর্ঘটনা)\S*\s+.*(?:রক্ত|ভেঙে|ভেঙ্গে|আঘাত|মাথা)"
             r"|মাথা\s+ফেটে|(?:গাড়ি|ট্রাক|বাস|মোটরসাইকেল)\S*\s+(?:\S+\s+)?ধাক্কা\S*|(?:ছাদ|গাছ)\s+থেকে\s+(?:\S+\s+)?পড়ে", EMERGENCY_LABEL),
)


def urgent_reasons(text: str) -> list[UrgentRule]:
    """Rules whose pattern appears in the text and is not negated just before it."""
    matched = []
    for rule in RULES:
        for match in rule.pattern.finditer(text):
            if not NEGATION.search(text[max(0, match.start() - 80):match.start()]):
                matched.append(rule)
                break
    return matched


def urgent_reasons_bangla(text: str) -> list[UrgentRule]:
    """The same check on Bangla words. A symptom followed by "নেই" (is not there) is skipped."""
    text = normalize_bangla(text)
    matched = []
    for rule in BANGLA_RULES:
        for match in rule.pattern.finditer(text):
            if not _BN_DENIED.search(text[match.end():match.end() + 60]):
                matched.append(rule)
                break
    return matched


def check_utterance(english: str = "", bangla: str = "") -> list[UrgentRule]:
    """Urgent rules on everything we know about one message: the English and the Bangla words.

    A hit in either language is enough, because a translation can lose the urgent word.
    Text in one field that is really the other language is still checked."""
    found = []
    for text in (english, bangla):
        for rule in urgent_reasons(text or "") + urgent_reasons_bangla(text or ""):
            if rule.reason not in [r.reason for r in found]:
                found.append(rule)
    return found


def specialist_view(scores_by_label: dict, recommended: list[str], rule_specialties: list[str], rows: int = 3) -> dict:
    """What the result screen shows next to the advice, so the two never disagree.

    scores_by_label: the model's score for every label. Emergency Medicine is not a
    specialist to book: it is reported once as `emergency_signal`, never as a row.
    Rows: the recommended specialties first (marked, with where the pick came from),
    then the next-best specialists by model score.
    """
    specialists = sorted(((label, score) for label, score in scores_by_label.items() if label != EMERGENCY_LABEL),
                         key=lambda item: item[1], reverse=True)
    picked = [label for label in recommended if label != EMERGENCY_LABEL and label in scores_by_label]
    display = [{"specialty": label, "score": float(scores_by_label[label]), "recommended": True,
                "source": "rule" if label in rule_specialties else "model"} for label in picked]
    for label, score in specialists:
        if len(display) >= rows:
            break
        if label not in picked:
            display.append({"specialty": label, "score": float(score), "recommended": False, "source": "model"})
    emergency = scores_by_label.get(EMERGENCY_LABEL)
    return {"display_scores": display, "emergency_signal": None if emergency is None else float(emergency)}


def primary_specialty(recommended: list[str], predictions: list[dict]) -> str | None:
    """The one specialist every part of the page uses: the doctor list, booking,
    the care guide and the word explanation. Emergency Medicine only when nothing else is suggested."""
    for label in recommended:
        if label != EMERGENCY_LABEL:
            return label
    if recommended:
        return recommended[0]
    return predictions[0]["specialty"] if predictions else None


def recommend(text: str, predictions: list[dict], labels) -> dict:
    """Combine the urgent rules with the model's ranked predictions.

    predictions: the model's ranked list of {"specialty", "score"}.
    labels: every label the loaded model can output.
    """
    known = set(labels)
    rules = urgent_reasons(text)
    model_urgent = bool(predictions) and predictions[0]["specialty"] == EMERGENCY_LABEL
    others = [p for p in predictions if p["specialty"] != EMERGENCY_LABEL]

    # A clear model answer comes first; urgent rules add their specialty after it.
    # When the model points to Emergency Medicine or is unsure, the rule's specialty leads.
    model_clear = not model_urgent and bool(others) and others[0]["score"] >= MODEL_CLEAR_SCORE
    recommended = [others[0]["specialty"]] if model_clear else []
    for rule in rules:
        if rule.specialty != EMERGENCY_LABEL and rule.specialty in known and rule.specialty not in recommended:
            recommended.append(rule.specialty)
    if not recommended and others:
        # Without a rule, trust the model's best real specialty, unless the model
        # was confident it was an emergency and the alternatives are weak.
        if not model_urgent or others[0]["score"] >= SECOND_CHOICE_MIN_SCORE:
            recommended.append(others[0]["specialty"])

    close_call = False
    if len(recommended) == 1 and others:
        best = recommended[0]
        runners = [p for p in others if p["specialty"] != best]
        best_score = next((p["score"] for p in others if p["specialty"] == best), None)
        if runners and runners[0]["score"] >= SECOND_CHOICE_MIN_SCORE:
            if rules or best_score is None or best_score - runners[0]["score"] < CLOSE_CALL_MARGIN:
                recommended.append(runners[0]["specialty"])
                close_call = not rules
    if not recommended and EMERGENCY_LABEL in known:
        recommended.append(EMERGENCY_LABEL)
    recommended = recommended[:2]

    # Only the explainable rules raise a full alert. The model on its own can lean
    # toward Emergency Medicine for harmless wording, so that gives a softer caution.
    if rules:
        level, reasons = "urgent", [rule.reason for rule in rules]
        message = (f"This may need urgent care. If symptoms are severe, sudden or getting worse, "
                   f"call {EMERGENCY_NUMBER} or go to the nearest hospital emergency now.")
    elif model_urgent:
        level, reasons = "caution", ["The model ranked Emergency Medicine first for this description."]
        message = (f"If your symptoms are severe, sudden or getting worse, call {EMERGENCY_NUMBER} "
                   "or go to the nearest hospital emergency.")
    else:
        level, reasons, message = None, [], ""
    return {
        "primary_specialty": primary_specialty(recommended, predictions),
        "urgent": {"is_urgent": level == "urgent", "level": level, "reasons": reasons, "message": message,
                   "source": "rules" if rules else ("model" if model_urgent else None)},
        "recommended_specialties": recommended,
        "close_call": close_call,
    }
