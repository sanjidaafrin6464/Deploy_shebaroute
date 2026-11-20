import threading
from pathlib import Path
from ..inspect_model import inspect_model
from ..text import EnglishGuard, clean_text
from ..errors import ServiceError
from ..safety import EMERGENCY_LABEL, recommend, specialist_view, urgent_reasons
from ..explain import explain


class SpecialtyClassifier:
    def __init__(self, model_dir: Path, device: str):
        inspect_model(model_dir)
        import torch
        from transformers import AutoTokenizer, AutoModelForSequenceClassification
        self.torch = torch
        self.device = torch.device(device)
        self.tokenizer = AutoTokenizer.from_pretrained(str(model_dir), local_files_only=True)
        self.model, info = AutoModelForSequenceClassification.from_pretrained(
            str(model_dir), local_files_only=True, use_safetensors=True, output_loading_info=True
        )
        if info.get("missing_keys") or info.get("mismatched_keys") or info.get("error_msgs"):
            raise ValueError("The exported model did not load all trained tensors; refusing a newly initialized head.")
        self.model.to(self.device).eval()
        self.labels = self.model.config.id2label
        if len(self.labels) != self.model.config.num_labels or len(self.tokenizer) != self.model.config.vocab_size:
            raise ValueError("Saved model and tokenizer configuration do not match.")
        self.guard = EnglishGuard(self.tokenizer.get_vocab())
        self.lock = threading.Lock()

    def _class_scores(self, texts, class_index):
        """The model's score for one specialty on each text, in a single batch."""
        inputs = self.tokenizer(texts, return_tensors="pt", truncation=True, max_length=256, padding=True)
        inputs = {key: value.to(self.device) for key, value in inputs.items()}
        with self.torch.inference_mode():
            probabilities = self.torch.softmax(self.model(**inputs).logits.float(), dim=-1)
        return probabilities[:, class_index].cpu().tolist()

    def predict(self, text: str):
        text = clean_text(text)
        if not self.lock.acquire(blocking=False):
            raise ServiceError("A prediction is in progress. Please try again shortly.", "busy", 429)
        try:
            self.guard.check(text)
            full_length = len(self.tokenizer(text, truncation=False)["input_ids"])
            inputs = self.tokenizer(text, return_tensors="pt", truncation=True, max_length=256)
            inputs = {key: value.to(self.device) for key, value in inputs.items()}
            with self.torch.inference_mode():
                logits = self.model(**inputs).logits
                probabilities = self.torch.softmax(logits.float(), dim=-1)[0]
                scores, indices = probabilities.topk(3)
            # Raw top 3 stays exactly as before (evaluation and metrics read it).
            predictions = [{"rank": rank + 1, "specialty": self.labels[int(index)], "score": float(score)}
                           for rank, (score, index) in enumerate(zip(scores.cpu().tolist(), indices.cpu().tolist()))]
            advice = recommend(text, predictions, self.labels.values())
            scores_by_label = {self.labels[i]: float(p) for i, p in enumerate(probabilities.cpu().tolist())}
            # Explain the specialty the patient is told to see, not a label they are not shown.
            explained = next((s for s in advice["recommended_specialties"] if s != EMERGENCY_LABEL), predictions[0]["specialty"])
            explained_index = next(int(i) for i, label in self.labels.items() if label == explained)
            explanation = {"specialty": explained, "method": "word_removal",
                           "words": explain(text, lambda variants: self._class_scores(variants, explained_index))}
            view = specialist_view(scores_by_label, advice["recommended_specialties"],
                                   [rule.specialty for rule in urgent_reasons(text)])
            if not any(p["specialty"] == EMERGENCY_LABEL for p in predictions):
                view["emergency_signal"] = None  # only surfaced when the model ranked it in its top three
            return {"explanation": explanation,"english_symptoms": text, "top_specialty": predictions[0], "second_specialty": predictions[1],
                    "third_specialty": predictions[2], "predictions": predictions, "truncated": full_length > 256,
                    "warnings": ["Only the first 256 tokens were used. Shorten the description and include the most relevant symptoms first."] if full_length > 256 else [],
                    "score_type": "uncalibrated_model_score",
                    **advice, **view}
        finally:
            self.lock.release()
