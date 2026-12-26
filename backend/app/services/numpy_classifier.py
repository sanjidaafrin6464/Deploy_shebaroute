"""The same trained specialty model, run inside the web app with NumPy only.

Used when the Hugging Face Space cannot answer (its GPU quota is spent, or it is asleep).
Vercel cannot hold PyTorch, so this file has the few operations a BERT classifier needs. The
weights are the original ones, downloaded once per server from the public model repository and
kept in memory. Results match the PyTorch model (tests/test_numpy_classifier.py).
"""
from __future__ import annotations

import json
import logging
import threading
import time
import unicodedata

from ..errors import ServiceError
from ..explain import explain
from ..safety import EMERGENCY_LABEL, recommend, specialist_view, urgent_reasons
from ..text import WORD, clean_text, english_script_check, load_symptom_words

logger = logging.getLogger(__name__)
MAX_TOKENS = 256
MAX_WEIGHTS = 600 * 1024 * 1024
RETRY_AFTER = 60


def wordpieces(text: str, vocab: dict) -> list[int]:
    """BERT's uncased tokenizer: lower case, no accents, split punctuation, longest pieces first."""
    text = "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")
    # Punctuation stands alone; other symbols such as "°" stay inside their word, as in BERT.
    alone = lambda c: (c.isascii() and not c.isalnum() and not c.isspace()) or unicodedata.category(c).startswith("P")
    ids = []
    for word in "".join(f" {c} " if alone(c) else c for c in text).split():
        pieces, start = [], 0
        while start < len(word) <= 100:
            for end in range(len(word), start, -1):
                piece = ("##" if start else "") + word[start:end]
                if piece in vocab:
                    pieces.append(vocab[piece]); start = end
                    break
            else:
                pieces = []
                break
        ids += pieces or [vocab["[UNK]"]]
    return [vocab["[CLS]"], *ids[:MAX_TOKENS - 2], vocab["[SEP]"]]


class NumpyBert:
    def __init__(self, weights, config: dict, vocab: dict):
        import numpy
        self.np, self.vocab = numpy, vocab
        self.labels = {int(k): v for k, v in config["id2label"].items()}
        self.heads, self.layers = config["num_attention_heads"], config["num_hidden_layers"]
        if config.get("hidden_act") != "gelu" or config.get("model_type") != "bert":
            raise ValueError("Unexpected model architecture.")
        self.eps = config["layer_norm_eps"]
        size = int.from_bytes(weights[:8], "little")
        header = json.loads(bytes(weights[8:8 + size]))
        self.w = {}
        for name, info in header.items():
            if name == "__metadata__":
                continue
            if info["dtype"] != "F32":
                raise ValueError("Unexpected weight type.")
            low, high = info["data_offsets"]
            self.w[name] = numpy.frombuffer(weights, "<f4", (high - low) // 4, 8 + size + low).reshape(info["shape"])
        if self.w["classifier.weight"].shape[0] != len(self.labels):
            raise ValueError("Weights and labels do not match.")

    def _dense(self, x, name):
        return x @ self.w[name + ".weight"].T + self.w[name + ".bias"]

    def _norm(self, x, name):
        mean = x.mean(-1, keepdims=True)
        return (x - mean) / self.np.sqrt(((x - mean) ** 2).mean(-1, keepdims=True) + self.eps) * self.w[name + ".weight"] + self.w[name + ".bias"]

    def _gelu(self, x):
        # erf to about 1e-7 (Abramowitz and Stegun 7.1.26); NumPy has none.
        np = self.np
        z = np.abs(x) / np.float32(2 ** .5)
        t = 1 / (1 + np.float32(.3275911) * z)
        erf = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - .284496736) * t + .254829592) * t * np.exp(-z * z)
        return (x * (1 + np.sign(x) * erf) / 2).astype("float32")

    def probabilities(self, texts):
        np = self.np
        tokens = [wordpieces(t, self.vocab) for t in texts]
        longest = max(map(len, tokens))
        ids = np.array([t + [0] * (longest - len(t)) for t in tokens])
        hidden_mask = np.where(np.arange(longest) < np.array([[len(t)] for t in tokens]), 0, np.float32(-1e9))[:, None, None, :]
        w, e = self.w, "bert.embeddings."
        x = self._norm(w[e + "word_embeddings.weight"][ids] + w[e + "position_embeddings.weight"][:longest]
                       + w[e + "token_type_embeddings.weight"][0], e + "LayerNorm")
        count, length, width = x.shape
        split = lambda y: y.reshape(count, length, self.heads, -1).transpose(0, 2, 1, 3)
        for i in range(self.layers):
            p = f"bert.encoder.layer.{i}."
            q, k, v = (split(self._dense(x, p + "attention.self." + n)) for n in ("query", "key", "value"))
            scores = q @ k.transpose(0, 1, 3, 2) / np.float32((width // self.heads) ** .5) + hidden_mask
            scores = np.exp(scores - scores.max(-1, keepdims=True))
            mixed = (scores / scores.sum(-1, keepdims=True) @ v).transpose(0, 2, 1, 3).reshape(count, length, width)
            x = self._norm(x + self._dense(mixed, p + "attention.output.dense"), p + "attention.output.LayerNorm")
            inner = self._dense(self._gelu(self._dense(x, p + "intermediate.dense")), p + "output.dense")
            x = self._norm(x + inner, p + "output.LayerNorm")
        logits = self._dense(np.tanh(self._dense(x[:, 0], "bert.pooler.dense")), "classifier")
        logits = np.exp(logits - logits.max(-1, keepdims=True))
        return logits / logits.sum(-1, keepdims=True)

    def check_english(self, text):
        """langid is not available here: most words must be ones the model or our symptom list knows."""
        english_script_check(text)
        known = load_symptom_words()
        words = [w.lower().split("'")[0] for w in WORD.findall(text) if len(w) > 1 or w.lower() == "i"]
        if sum(w in self.vocab or w in known for w in words) * 2 <= len(words):
            raise ServiceError("The text could not be verified as English.", "english_required")

    def predict(self, text: str) -> dict:
        """The same fields as SpecialtyClassifier.predict."""
        text = clean_text(text)
        self.check_english(text)
        row = self.probabilities([text])[0]
        order = row.argsort()[::-1][:3]
        predictions = [{"rank": r + 1, "specialty": self.labels[int(i)], "score": float(row[i])} for r, i in enumerate(order)]
        advice = recommend(text, predictions, self.labels.values())
        index = next(i for i, label in self.labels.items() if label == advice["primary_specialty"])
        view = specialist_view({self.labels[i]: float(p) for i, p in enumerate(row)}, advice["recommended_specialties"],
                               [rule.specialty for rule in urgent_reasons(text)])
        if not any(p["specialty"] == EMERGENCY_LABEL for p in predictions):
            view["emergency_signal"] = None
        truncated = len(wordpieces(text, self.vocab)) >= MAX_TOKENS
        return {"explanation": {"specialty": advice["primary_specialty"], "method": "word_removal",
                                "words": explain(text, lambda variants: self.probabilities(variants)[:, index].tolist())},
                "english_symptoms": text, "top_specialty": predictions[0], "second_specialty": predictions[1],
                "third_specialty": predictions[2], "predictions": predictions, "truncated": truncated,
                "warnings": ["Only the first 256 tokens were used. Shorten the description and include the most relevant symptoms first."] if truncated else [],
                "score_type": "uncalibrated_model_score", **advice, **view}


class InAppClassifier:
    """Downloads the public model on first use and keeps it. A failed download is retried after a minute."""

    def __init__(self, repo: str, base: str = "https://huggingface.co"):
        self.url = f"{base}/{repo}/resolve/main/" if repo else ""
        self.model, self.failed_at, self.lock = None, None, threading.Lock()

    def _get(self, client, name) -> bytearray:
        with client.stream("GET", self.url + name) as reply:
            reply.raise_for_status()
            data = bytearray()
            for block in reply.iter_bytes(1 << 20):
                data += block
                if len(data) > MAX_WEIGHTS:
                    raise ValueError("The model file is larger than expected.")
            return data

    def load(self) -> NumpyBert:
        with self.lock:
            if self.model is None:
                if not self.url or (self.failed_at and time.monotonic() - self.failed_at < RETRY_AFTER):
                    raise ServiceError("The specialty model is unavailable.", "service_unavailable", 503)
                try:
                    import httpx
                    started = time.monotonic()
                    with httpx.Client(follow_redirects=True, timeout=30) as client:
                        config = json.loads(self._get(client, "config.json"))
                        words = self._get(client, "vocab.txt").decode("utf-8").splitlines()
                        self.model = NumpyBert(self._get(client, "model.safetensors"), config, {w: i for i, w in enumerate(words)})
                    logger.warning("Specialty model loaded inside the app in %.1f s.", time.monotonic() - started)
                except Exception as error:
                    self.failed_at = time.monotonic()
                    logger.warning("In-app specialty model could not load: %s", error)
                    raise ServiceError("The specialty model is unavailable.", "service_unavailable", 503) from None
            return self.model

    def predict(self, text):
        return self.load().predict(text)
