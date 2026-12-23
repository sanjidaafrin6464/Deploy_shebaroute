"""Rule-based urgent-symptom check and the final specialty recommendation.

The rules run on the confirmed English text, before anyone reads the model's
scores, so a serious symptom is always flagged even when the model is unsure.
Each rule is a plain, readable pattern that can be explained to a patient.
"""
import re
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

NEGATION = re.compile(r"\b(no|not|never|without|denies|deny|don't|dont|doesn't|didn't|haven't|hasn't)\b(\W+\w+){0,3}\W*$")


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
          r"\b(vomit\w*|throw\w* up)\W+(\w+\W+){0,2}?blood|\bblood\W+(\w+\W+){0,2}?(vomit|stool|poop)|\bblack\W+(\w+\W+){0,1}?stools?",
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
          r"\b(poison\w*|overdose\w*|swallowed (pills|medicine|tablets|chemical\w*|bleach)|snake\s?bite)\b",
          EMERGENCY_LABEL),
)


def urgent_reasons(text: str) -> list[UrgentRule]:
    """Rules whose pattern appears in the text and is not negated just before it."""
    matched = []
    for rule in RULES:
        for match in rule.pattern.finditer(text):
            if not NEGATION.search(text[max(0, match.start() - 40):match.start()]):
                matched.append(rule)
                break
    return matched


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
