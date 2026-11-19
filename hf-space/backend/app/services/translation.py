"""Native Windows/Linux CPU translation using built-in Transformers M2M100."""
import re
import threading
import unicodedata
from pathlib import Path
from ..errors import ServiceError
from ..text import EnglishGuard, clean_text


MODEL_ID = "facebook/m2m100_418M"


def split_bangla_sentences(text):
    text = clean_text(unicodedata.normalize("NFC", text))
    # Preserve punctuation, decimal numbers, negation, loanwords and medical terms.
    return [s.strip() for s in re.split(r"(?<=[।!?])\s*|(?<=\.)\s+", text) if s.strip()]


class BanglaTranslator:
    def __init__(self, model_name: str, device: str):
        if device != "cpu":
            raise ValueError("This release supports CPU inference only.")
        if model_name != MODEL_ID and not Path(model_name).is_dir():
            raise ValueError(f"Use {MODEL_ID} or a local downloaded M2M100 folder.")
        import torch
        from transformers import M2M100Tokenizer, M2M100ForConditionalGeneration
        self.torch, self.device = torch, torch.device("cpu")
        # Public checkpoint: never send an old HF token or execute remote code.
        self.tokenizer = M2M100Tokenizer.from_pretrained(model_name, src_lang="bn", token=False)
        local_safetensors = (Path(model_name) / "model.safetensors").is_file()
        self.model = M2M100ForConditionalGeneration.from_pretrained(
            model_name, token=False, torch_dtype=torch.float32,
            attn_implementation="eager", use_safetensors=local_safetensors,
            weights_only=True,
        ).to("cpu").eval()
        self.english_language_id = self.tokenizer.get_lang_id("en")
        self.bangla_language_id = self.tokenizer.get_lang_id("bn")
        self.source_limit = min(512, int(self.model.config.max_position_embeddings))
        self.guard = EnglishGuard()
        self.lock = threading.Lock()

    def translate(self, text: str):
        if not self.lock.acquire(blocking=False):
            raise ServiceError("Text translation is busy. Please try again shortly.", "busy", 429)
        try:
            sentences = split_bangla_sentences(text)
            if not sentences:
                raise ServiceError("Enter a full Bangla symptom description.")
            self.tokenizer.src_lang = "bn"
            tokenized = [self.tokenizer(s, truncation=False)["input_ids"] for s in sentences]
            if any(len(tokens) > self.source_limit for tokens in tokenized):
                raise ServiceError("A Bangla sentence is too long. Break it into shorter sentences with punctuation.", "text_too_long")
            generated = []
            # Batch size one bounds CPU memory. No silently truncated input.
            for sentence in sentences:
                inputs = self.tokenizer(sentence, return_tensors="pt", padding=True, truncation=False)
                with self.torch.inference_mode():
                    output = self.model.generate(**inputs, num_beams=5, do_sample=False,
                                                 forced_bos_token_id=self.english_language_id,
                                                 max_new_tokens=256, num_return_sequences=1)
                if output.shape[-1] >= 257:
                    raise ServiceError("Translation reached its length limit. Shorten the sentence.", "translation_incomplete")
                generated.extend(self.tokenizer.batch_decode(output, skip_special_tokens=True, clean_up_tokenization_spaces=True))
            english = clean_text(" ".join(generated))
            if len(english) <= 10:
                raise ServiceError("The translation was too short to use. Please describe your symptoms in more detail.", "translation_unclear")
            self.guard.check(english)
            return english
        finally:
            self.lock.release()

    def to_bangla(self, english: str):
        """Read the understood English back in Bangla, so people who don't read English can confirm it."""
        english = clean_text(english)
        if not self.lock.acquire(blocking=False):
            raise ServiceError("Text translation is busy. Please try again shortly.", "busy", 429)
        try:
            self.tokenizer.src_lang = "en"
            inputs = self.tokenizer(english, return_tensors="pt", truncation=True, max_length=self.source_limit)
            with self.torch.inference_mode():
                output = self.model.generate(**inputs, num_beams=3, do_sample=False,
                                             forced_bos_token_id=self.bangla_language_id,
                                             max_new_tokens=256, num_return_sequences=1)
            bangla = clean_text(self.tokenizer.batch_decode(output, skip_special_tokens=True)[0])
            if not any("\u0980" <= c <= "\u09FF" for c in bangla):
                raise ServiceError("Could not show this in Bangla. Check the English instead.", "readback_failed")
            return bangla
        finally:
            self.tokenizer.src_lang = "bn"
            self.lock.release()
