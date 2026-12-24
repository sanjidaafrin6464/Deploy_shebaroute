"""Vercel runs several copies of the app that share no memory: any of them may take the next turn."""
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.main import create_app
from tests.test_call_agent import FakeModels


class TwoServerTests(unittest.TestCase):
    def servers(self, **settings):
        base = dict(load_models=False, model_dir=Path("/missing"), appointments_mode="demo", care_guide_llm_url="", care_guide_llm_key="",
                    speech_api_url="", speech_api_key="", hf_api_token="", appointments_token="", voice_state_secret="")
        clients = []
        for _ in range(2):
            app = create_app(replace(Settings.from_env(), **{**base, **settings}))
            app.state.models = FakeModels()
            clients.append(TestClient(app))
        return clients

    def test_a_call_moves_between_servers_without_any_key_configured(self):
        clients = self.servers()
        reply = clients[0].post("/api/voice/start", json={"phone": "01700000000"}).json()
        for turn, item in enumerate(("1", "I have been having a headache for a long time.", "1", "2", "Mirpur", "1"), 1):
            response = clients[turn % 2].post("/api/voice/turn", data={"call_token": reply["call_token"], "digit" if len(item) == 1 else "text": item})
            self.assertEqual(response.status_code, 200, f"turn {turn} ({item}): {response.text}")
            reply = response.json()
        self.assertEqual(reply["outcome"], "booked")


if __name__ == "__main__":
    unittest.main()
