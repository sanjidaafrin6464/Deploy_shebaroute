"""Review hints only: never rewrite the model's output or make diagnoses."""
import re


def review_hints(source, english):
    hints = ["Check symptoms, body location, duration and severity before confirming the English text."]
    if re.search(r"(?<![\u0980-\u09FF])(?:না|নেই|নয়|নয়|ছাড়া|ছাড়া|হয়নি|হয়নি)(?![\u0980-\u09FF])", source):
        hints.append("Your Bangla includes negative wording. Check that the English preserves what you do NOT have.")
    normalized = source.translate(str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789"))
    numbers = re.findall(r"\d+(?:\.\d+)?", normalized)
    if any(n not in re.findall(r"\d+(?:\.\d+)?", english) for n in numbers):
        hints.append("Review all numbers and durations: some source digits are not shown as digits in English. They may have been written as words or changed.")
    return hints
