"""The in-app copy of the specialty model: arithmetic, tokenizer and when it is used."""
import json
import math
import unittest
from dataclasses import replace
from unittest.mock import patch

import numpy as np

from backend.app.config import Settings
from backend.app.errors import ServiceError
from backend.app.services.numpy_classifier import InAppClassifier, NumpyBert, wordpieces
from backend.app.services.remote_models import RemoteModels

VOCAB = {w: i for i, w in enumerate("[PAD] [UNK] [CLS] [SEP] i have a cough ##s ##ing pain my chest , fever 38 ° ##c".split())}
LABELS = ["Pulmonology", "Cardiology", "Emergency Medicine"]


def tiny_model():
    """A real, very small BERT with fixed random weights, in the safetensors format."""
    rng, h = np.random.default_rng(1), 8
    shapes = {"bert.embeddings.word_embeddings.weight": (len(VOCAB), h), "bert.embeddings.position_embeddings.weight": (256, h),
              "bert.embeddings.token_type_embeddings.weight": (2, h), "bert.pooler.dense.weight": (h, h), "bert.pooler.dense.bias": (h,),
              "classifier.weight": (3, h), "classifier.bias": (3,), "bert.embeddings.LayerNorm.weight": (h,), "bert.embeddings.LayerNorm.bias": (h,)}
    p = "bert.encoder.layer.0."
    for name, (a, b) in {"attention.self.query": (h, h), "attention.self.key": (h, h), "attention.self.value": (h, h), "attention.output.dense": (h, h),
                         "intermediate.dense": (16, h), "output.dense": (h, 16)}.items():
        shapes[p + name + ".weight"], shapes[p + name + ".bias"] = (a, b), (a,)
    for name in ("attention.output.LayerNorm", "output.LayerNorm"):
        shapes[p + name + ".weight"] = shapes[p + name + ".bias"] = (h,)
    header, body = {}, b""
    for name, shape in shapes.items():
        data = rng.normal(size=shape).astype("<f4").tobytes()
        header[name] = {"dtype": "F32", "shape": list(shape), "data_offsets": [len(body), len(body) + len(data)]}
        body += data
    head = json.dumps(header).encode()
    config = {"id2label": dict(enumerate(LABELS)), "num_attention_heads": 2, "num_hidden_layers": 1, "hidden_act": "gelu",
              "model_type": "bert", "layer_norm_eps": 1e-12}
    return NumpyBert(bytearray(len(head).to_bytes(8, "little") + head + body), config, VOCAB)


class ModelTests(unittest.TestCase):
    def test_tokenizer(self):
        words = lambda t: [list(VOCAB)[i] for i in wordpieces(t, VOCAB)][1:-1]
        self.assertEqual(words("I have COUGHS, fever"), ["i", "have", "a"][:2] + ["cough", "##s", ",", "fever"])
        self.assertEqual(words("cöughing xyz"), ["cough", "##ing", "[UNK]"])
        self.assertEqual(len(wordpieces("cough " * 999, VOCAB)), 256)

    def test_gelu_matches_the_exact_formula(self):
        x = np.linspace(-6, 6, 200, dtype="float32")
        exact = [v * (1 + math.erf(v / math.sqrt(2))) / 2 for v in x.tolist()]
        self.assertLess(np.abs(tiny_model()._gelu(x) - exact).max(), 1e-5)

    def test_padding_does_not_change_a_result(self):
        model = tiny_model()
        alone, padded = model.probabilities(["i have a cough"])[0], model.probabilities(["i have a cough", "i have a cough , fever my chest pain"])[0]
        np.testing.assert_allclose(alone, padded, rtol=1e-4)
        self.assertAlmostEqual(float(alone.sum()), 1, places=5)

    def test_result_has_the_fields_the_page_needs_and_urgent_rules_run(self):
        result = tiny_model().predict("I have chest pain")
        self.assertTrue(result["urgent"]["is_urgent"])
        for field in ("predictions", "display_scores", "explanation", "recommended_specialties", "primary_specialty", "top_specialty"):
            self.assertIn(field, result)

    def test_other_languages_are_refused(self):
        for text in ("pet e betha korche khub", "আমার কাশি"):
            with self.assertRaises(ServiceError):
                tiny_model().predict(text)


class FallbackTests(unittest.TestCase):
    def remote(self, repo="someone/model"):
        remote = RemoteModels(replace(Settings.from_env(), in_app_model_repo=repo))
        remote.in_app.model = tiny_model() if repo else None
        return remote

    def test_used_when_the_space_has_no_quota_then_the_space_rests(self):
        remote, calls = self.remote(), []
        def call(self, api, *args, **kwargs):
            calls.append(api)
            raise ServiceError("quota", "gpu_quota", 429)
        with patch.object(RemoteModels, "get"), patch.object(RemoteModels, "call", call):
            self.assertIn("predictions", remote.run("classifier", "predict", "I have a cough"))
            remote.run("classifier", "predict", "I have a cough")
        self.assertEqual(calls, ["/predict"])

    def test_space_answer_is_used_when_it_works(self):
        with patch.object(RemoteModels, "get"), patch.object(RemoteModels, "call", return_value={"predictions": "space"}):
            self.assertEqual(self.remote().run("classifier", "predict", "I have a cough"), {"predictions": "space"})

    def test_original_error_when_there_is_no_backup(self):
        for remote in (self.remote(""), self.remote()):
            remote.in_app.model = None
            with patch.object(RemoteModels, "get"), patch.object(RemoteModels, "call", side_effect=ServiceError("quota", "gpu_quota", 429)), \
                 patch.object(InAppClassifier, "_get", side_effect=OSError("offline")):
                with self.assertRaises(ServiceError) as caught:
                    remote.run("classifier", "predict", "I have a cough")
            self.assertEqual(caught.exception.code, "gpu_quota")

    def test_labels_and_health_survive_a_missing_space(self):
        remote = self.remote()
        with patch.object(RemoteModels, "call", side_effect=ServiceError("down", "model_service_unavailable", 503)):
            self.assertEqual(remote.health(force=True)["models"]["classifier"]["status"], "ready")
            self.assertEqual(list(remote.labels().values()), LABELS)


if __name__ == "__main__":
    unittest.main()
