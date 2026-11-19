"""Protocol tests use explicit fixtures, never production translation fallbacks."""
import contextlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend.app.config import Settings, DEFAULT_TRANSLATION_MODEL
from backend.app.services.translation import BanglaTranslator, MODEL_ID
from scripts.prepare_local_env import prepare


class NativeTranslationTests(unittest.TestCase):
    def test_default_and_legacy_settings_use_native_model(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(Settings.from_env().text_translation_model, "facebook/m2m100_418M")
        for old in ("ai4bharat/indictrans2-indic-en-dist-200M", "Helsinki-NLP/opus-mt-bn-en"):
            with patch.dict(os.environ, {"TEXT_TRANSLATION_MODEL": old}):
                self.assertEqual(Settings.from_env().text_translation_model, MODEL_ID)

    def test_env_migration_preserves_other_settings_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / ".env"
            path.write_text("GOOGLE_PLACES_API_KEY=TEST-PRIVATE-KEY\nTEXT_TRANSLATION_MODEL=ai4bharat/indictrans2-indic-en-dist-200M\nLOAD_MODELS=0\n")
            with contextlib.redirect_stdout(__import__('io').StringIO()):
                prepare(root)
                first = path.read_text()
                prepare(root)
            self.assertEqual(first, path.read_text())
            self.assertIn("GOOGLE_PLACES_API_KEY=TEST-PRIVATE-KEY", first)
            self.assertIn("LOAD_MODELS=0", first)
            self.assertIn("TEXT_TRANSLATION_MODEL=facebook/m2m100_418M", first)

    def test_native_loader_uses_bn_english_bos_cpu_and_public_checkpoint(self):
        seen = {}
        class TokenizerFixture:
            src_lang = "bn"
            @classmethod
            def from_pretrained(cls, name, **kwargs):
                seen['tokenizer'] = (name, kwargs)
                return cls()
            def get_lang_id(self, code):
                seen.setdefault('languages', []).append(code)
                return {'en': 77, 'bn': 88}[code]
            def __call__(self, text, **kwargs):
                seen.setdefault('source_sentences', []).append(text)
                return {'input_ids': [1, 2, 3]}
            def batch_decode(self, *args, **kwargs):
                return ["This is an English translation contract fixture."]
        class ModelFixture:
            config = SimpleNamespace(max_position_embeddings=1024)
            @classmethod
            def from_pretrained(cls, name, **kwargs):
                seen['model'] = (name, kwargs)
                return cls()
            def to(self, device):
                seen['device'] = device
                return self
            def eval(self):
                return self
            def generate(self, **kwargs):
                seen['generation'] = kwargs
                return SimpleNamespace(shape=(1, 10))
        torch_fixture = SimpleNamespace(device=lambda s: s, float32='float32', inference_mode=contextlib.nullcontext)
        transformers_fixture = SimpleNamespace(M2M100Tokenizer=TokenizerFixture, M2M100ForConditionalGeneration=ModelFixture)
        with patch.dict(sys.modules, {'torch': torch_fixture, 'transformers': transformers_fixture}):
            with patch('backend.app.services.translation.EnglishGuard', return_value=SimpleNamespace(check=lambda text: None)):
                service = BanglaTranslator(MODEL_ID, 'cpu')
                service.translate('আমার কাশি হচ্ছে।')
        self.assertEqual(seen['device'], 'cpu')
        self.assertEqual(seen['tokenizer'][1]['src_lang'], 'bn')
        self.assertFalse(seen['tokenizer'][1]['token'])
        self.assertFalse(seen['model'][1]['token'])
        self.assertTrue(seen['model'][1]['weights_only'])
        self.assertNotIn('trust_remote_code', seen['model'][1])
        self.assertEqual(seen['languages'], ['en', 'bn'])
        self.assertEqual(seen['generation']['forced_bos_token_id'], 77)
        self.assertFalse(seen['generation']['do_sample'])


if __name__ == '__main__':
    unittest.main()
