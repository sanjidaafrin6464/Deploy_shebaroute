"""Runs actual CPU text-model inference after dependencies/access are configured."""
import os
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dotenv import load_dotenv
from backend.app.config import ROOT, Settings
from backend.app.services.translation import BanglaTranslator
from backend.app.translation_review import review_hints

load_dotenv(ROOT / ".env")
settings = Settings.from_env()
import torch
torch.set_num_threads(settings.cpu_threads)
started = time.perf_counter()
translator = BanglaTranslator(settings.text_translation_model, "cpu")
print(f"Loaded real model on CPU in {time.perf_counter()-started:.1f}s. No placeholder outputs.")
for bangla in ["আমার বুকে ব্যথা নেই। তিন দিন ধরে কাশি হচ্ছে।", "২ দিন ধরে মাথা ব্যথা এবং ১০১ ডিগ্রি জ্বর আছে।"]:
    start = time.perf_counter()
    english = translator.translate(bangla)
    print("Bangla:", bangla)
    print("English:", english)
    print("Review:", *review_hints(bangla, english), sep="\n- ")
    print(f"Elapsed: {time.perf_counter()-start:.1f}s\n")
print("A bilingual human must check preservation of negation, numbers and symptom meaning. This is a smoke test, not an accuracy benchmark.")
