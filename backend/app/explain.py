"""Which words drove the model's answer (occlusion: remove a word, see how much the score drops)."""
import re

WORD = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
MAX_WORDS = 40
TOP_WORDS = 3
# Filler words never shown as a reason, even if removing them changes the score a little.
STOPWORDS = frozenset("""a an the i me my mine we our you your he she his her it its they them their is am are was were
be been being have has had do does did and or but if so of to in on at by for from with as since when while after
before this that these those there here very really also just too not no can could would should will shall may
might all any some much many more most every since ago now then than feel feels feeling felt get gets got getting""".split())


def explain(text: str, score_fn, top_words: int = TOP_WORDS) -> list[dict]:
    """Rank the words in `text` by how much removing each lowers the model's score.

    score_fn(list_of_texts) -> list of scores for the class being explained,
    with the first text being the original.
    """
    matches = list(WORD.finditer(text))[:MAX_WORDS]
    candidates = [m for m in matches if m.group().lower() not in STOPWORDS]
    if not candidates:
        return []
    variants = [text] + [(text[:m.start()] + text[m.end():]).strip() for m in candidates]
    scores = score_fn(variants)
    base = scores[0]
    drops = {}
    for match, score in zip(candidates, scores[1:]):
        word = match.group().lower()
        drops[word] = max(drops.get(word, 0.0), base - score)
    ranked = sorted(((w, d) for w, d in drops.items() if d > 0.01), key=lambda item: -item[1])[:top_words]
    return [{"word": word, "weight": round(drop, 3)} for word, drop in ranked]
