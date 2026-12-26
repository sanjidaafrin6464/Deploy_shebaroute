"""Call agent: scripted calls through the real rules, policy, look-ups and booking code.

The classifier is a labelled fixture here (fixed scores), so these tests prove the agent's
behaviour, not the model's accuracy.
"""
import io
import json
import logging
import shutil
import tempfile
import time
import unittest
import wave
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.agent import phrases, policy
from backend.app.agent.catalogue import Places, Questions, Symptoms
from backend.app.agent.planner import Planner, PlannerError
from backend.app.agent.state import CallState, TokenSigner
from backend.app.config import ROOT, Settings
from backend.app.errors import ServiceError
from backend.app.main import create_app
from backend.app.safety import check_utterance

DATA = ROOT / "backend" / "data"
COUGH = "তিন সপ্তাহ ধরে কাশি, কমছে না।"
CHEST = "আমার বাবার হঠাৎ বুকে ব্যথা, ঘামছে।"
CODE = {"X-Review-Code": "review-code"}


def scores(**named):
    rows = [{"rank": i + 1, "specialty": n.replace("_", " "), "score": s} for i, (n, s) in enumerate(named.items())]
    return {"predictions": rows, "explanation": {"words": [{"word": "cough", "weight": .4}]}, "urgent": {"is_urgent": False}}


class FakeModels:
    """Stands in for the model registry: fixed scores, fixed speech, no inference."""
    def __init__(self):
        self.prediction, self.speech, self.texts = scores(Pulmonology=.8, ENT=.06, Cardiology=.05), None, []

    def run(self, name, method, *args):
        value = {"classifier": self.prediction, "speech": self.speech, "text_translation": "I have had a cough for three weeks."}[name]
        if name == "classifier":
            self.texts.append(args[0])
        if isinstance(value, Exception):
            raise value
        return value

    def load(self): pass
    def health(self): return {"models": {}}
    def get(self, name): return self


class CallCase(unittest.TestCase):
    mode = "csv"
    extra = {}

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = Path(self.temp.name)
        for name in ("demo_doctors.csv", "provided_model_labels.json"):
            shutil.copy(DATA / name, self.data / name)
        settings = replace(Settings.from_env(), load_models=False, model_dir=Path("/missing"), data_dir=self.data, appointments_mode=self.mode,
                           care_guide_llm_url="", care_guide_llm_key="", speech_api_url="", speech_api_key="",
                           partner_access_code="partner-code", review_access_code="review-code", **self.extra)
        self.app = create_app(settings)
        self.models = self.app.state.models = FakeModels()
        self.client = TestClient(self.app)
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

    def call(self, *inputs, **start):
        """Runs a call: digits are key presses, anything else is said (typed Bangla)."""
        reply = self.client.post("/api/voice/start", json={"phone": "01700000000", **start})
        self.assertEqual(reply.status_code, 200, reply.text)
        self.reply = reply.json()
        for item in inputs:
            self.turn(item)
        return self.reply

    def turn(self, item):
        field = "digit" if len(item) == 1 else "text"
        reply = self.client.post("/api/voice/turn", data={"call_token": self.reply["call_token"], field: item})
        self.assertEqual(reply.status_code, 200, reply.text)
        self.reply = reply.json()
        return self.reply

    def ids(self):
        return [p["id"] for p in self.reply["say"]]

    def record(self):
        return json.loads((self.data / "calls" / f"{self.reply['call_id']}.json").read_text(encoding="utf-8"))

    def bookings(self):
        return self.client.get("/api/partner/requests", headers={"X-Partner-Code": "partner-code"}).json()["requests"]


class JourneyTests(CallCase):
    def test_rahima_books_a_chest_doctor(self):
        self.call()
        self.assertEqual(self.ids(), ["greeting", "consent"])
        self.assertEqual(self.reply["expects"], "keypress")
        self.turn("1")
        self.assertEqual((self.ids(), self.reply["expects"]), (["ask_problem"], "speech"))
        self.turn(COUGH)
        self.assertEqual(self.ids(), ["you_said", "symptom-cough", "confirm_keys"])
        self.assertEqual(self.models.texts, [])  # nothing is classified before she confirms
        self.turn("1")
        self.assertEqual(self.ids(), ["danger_question"])
        self.assertEqual(self.models.texts, [])  # nor before the danger signs are ruled out
        self.turn("2")
        self.assertEqual(self.ids(), ["ask_area"])  # clear answer: no follow-up question
        self.turn("সিরাজগঞ্জ")
        self.assertIn("specialty-pulmonology", self.ids())
        self.assertIn("dhaka_only", self.ids())
        self.assertEqual(self.bookings(), [])  # nothing is booked before the key press
        self.turn("1")
        self.assertEqual((self.reply["outcome"], self.reply["expects"]), ("booked", "none"))
        booking = self.reply["booking"]
        self.assertEqual(booking["specialty"], "Pulmonology")
        self.assertGreaterEqual(booking["serial"], 1)
        row, = self.bookings()
        self.assertEqual((row["slot"], row["phone"], row["status"]), (booking["slot"], "01700000000", "requested"))
        self.assertEqual(row["summary_bn"], COUGH)
        self.assertEqual(self.reply["sms"][0]["kind"], "confirmation")
        self.assertIn("সিরিয়াল " + phrases.bn_number(booking["serial"]), self.reply["sms"][0]["text"])
        self.assertLessEqual(self.reply["turns"], policy.MAX_TURNS)

    def test_karim_urgent_call_skips_everything(self):
        self.call("1", CHEST)
        self.assertEqual((self.ids(), self.reply["outcome"], self.reply["keys"]), (["urgent"], "urgent", ["9"]))
        self.assertEqual((self.models.texts, self.bookings(), self.reply["turns"]), ([], [], 1))
        self.assertNotIn("tool", [e["event"] for e in self.reply["trace"]])  # the planner never ran
        self.turn("1")
        self.assertEqual(self.ids(), ["urgent"])  # no key leads back to booking
        self.turn("9")
        self.assertEqual((self.ids(), self.reply["expects"]), (["connecting_999"], "none"))
        queue = self.client.get("/api/voice/reviews", headers=CODE).json()["calls"]
        self.assertEqual([(c["outcome"], c["priority"]) for c in queue], [("urgent", "urgent")])

    def test_saved_area_is_used(self):
        self.call("1", COUGH, "1", "2", area="Mirpur")
        self.assertTrue(any(i.startswith("chamber-") and i.endswith("-mirpur") for i in self.ids()), self.ids())
        self.assertNotIn("dhaka_only", self.ids())

    def test_second_offer_is_different_and_then_a_person(self):
        self.call("1", COUGH, "1", "2", "মিরপুর")
        first = self.ids()
        self.turn("2")
        self.assertNotEqual(self.ids(), first)
        self.turn("2"); self.turn("2")
        self.assertEqual((self.reply["outcome"], self.reply["outcome_reason"]), ("handoff", "no_suitable_slot"))

    def test_slot_taken_while_talking_offers_another(self):
        self.call("1", COUGH, "1", "2", "মিরপুর")
        appointments = self.app.state.appointments
        real, tried = appointments.create, []
        def taken_once(doctor_id, slot, *rest):
            tried.append(slot)
            if len(tried) == 1:
                raise ServiceError("Taken", "slot_unavailable", 409)
            return real(doctor_id, slot, *rest)
        with patch.object(appointments, "create", taken_once):
            self.turn("1")
            self.assertEqual((self.ids()[0], self.reply["stage"]), ("slot_taken", "offer"))
            self.turn("1")
        self.assertEqual(self.reply["outcome"], "booked")
        self.assertEqual(len(self.bookings()), 1)


class SpokenWordingTests(CallCase):
    def test_reported_calls_that_were_rejected(self):
        for text in ("My head has been aching for a long time.", "My stomach is aching and it's cold."):
            self.call("1", text)
            self.assertEqual(self.reply["stage"], "confirm", text)
            self.assertEqual(self.turn("1")["stage"], "danger")


class SafetyTests(CallCase):
    def test_urgent_words_win_at_every_spoken_stage(self):
        for steps in ([], [COUGH], [COUGH, "1"], [COUGH, "1", "2"], [COUGH, "1", "2", "মিরপুর"]):
            self.call("1", *steps, CHEST)
            self.assertEqual(self.reply["outcome"], "urgent", steps)
        self.assertEqual(self.bookings(), [])

    def test_danger_sign_keypress_goes_to_999(self):
        self.call("1", COUGH, "1", "1")
        self.assertEqual((self.ids(), self.reply["outcome"], self.models.texts), (["urgent"], "urgent", []))
        self.assertTrue(self.record()["danger_signs"])

    def test_english_alone_or_bangla_alone_is_enough(self):
        self.call("1", "I was bitten by a snake")
        self.assertEqual(self.reply["outcome"], "urgent")
        with patch.object(self.app.state.models, "run", side_effect=ServiceError("down", "service_unavailable", 503)):
            self.call("1", "সাপে কামড় দিয়েছে")  # translation is down: the Bangla rules still work
        self.assertEqual(self.reply["outcome"], "urgent")

    def test_words_lost_by_the_clean_up_are_still_checked(self):
        state, _ = self.app.state.call_agent.start("01700000000")
        self.app.state.call_agent.turn(state, "1")
        reply = self.app.state.call_agent.turn(state, heard={"raw": CHEST, "bangla": "আমার কাশি", "english": "I have a cough"})
        self.assertEqual(reply["outcome"], "urgent")

    def test_the_model_services_own_urgent_rule_is_respected(self):
        self.models.prediction = {**scores(Pulmonology=.9, ENT=.02), "urgent": {"is_urgent": True, "reasons": ["x"]}}
        self.assertEqual(self.call("1", COUGH, "1", "2")["outcome"], "urgent")

    def test_urgent_check_runs_even_after_the_time_limit(self):
        self.call("1", COUGH)
        with patch("time.time", return_value=time.time() + 400):
            self.turn(CHEST)
        self.assertEqual(self.reply["outcome"], "urgent")

    def test_no_follow_up_question_describes_an_emergency(self):
        for q in Questions(DATA).items.values():
            self.assertEqual(check_utterance(q["yes_en"], q["question_bn"]), [], q["question_id"])

    def test_the_agent_never_speaks_a_diagnosis_or_reassurance(self):
        for name, (bn, en) in phrases.FIXED.items():
            self.assertNotRegex(en.lower(), r"you have (?!said)(?!chest)\w+ disease|you are fine|nothing serious|diagnos|take .*(tablet|medicine)", name)


class ConsentTests(CallCase):
    def test_no_consent_ends_the_call_and_keeps_nothing(self):
        for keys in (["2"], ["5", "7"]):
            self.call(*keys)
            self.assertEqual((self.ids(), self.reply["expects"]), (["declined"], "none"))
        self.assertFalse((self.data / "calls").exists())

    def test_words_before_consent_are_not_processed(self):
        with patch.object(self.app.state.models, "run", side_effect=AssertionError("processed before consent")):
            self.call(COUGH)
        self.assertEqual(self.reply["stage"], "consent")
        self.assertNotIn(COUGH, json.dumps(self.reply["trace"], ensure_ascii=False))


class UnsureTests(CallCase):
    def test_two_failed_attempts_hand_over(self):
        self.call("1", "কলা আম কাঁঠাল")
        self.assertEqual(self.ids(), ["ask_again"])
        self.turn("কলা আম কাঁঠাল")
        self.assertEqual((self.reply["outcome"], self.reply["outcome_reason"]), ("handoff", "not_understood"))
        self.assertIn("handoff_demo", self.ids())  # never promises a call-back that will not come

    def test_say_it_again_replaces_the_first_words(self):
        self.call("1", "মাথা ব্যথা", "2")
        self.assertEqual((self.ids(), self.reply["expects"]), (["ask_again"], "speech"))
        self.turn(COUGH)
        self.assertIn("symptom-cough", self.ids())
        self.turn("2")
        self.assertEqual(self.reply["outcome"], "handoff")

    def test_wrong_key_repeats_the_question_once(self):
        self.call("1", COUGH, "1", "5")
        self.assertEqual(self.ids(), ["press_key", "danger_question"])
        self.turn("5")
        self.assertEqual(self.reply["outcome"], "handoff")
        self.assertEqual(self.client.get("/api/voice/reviews", headers=CODE).json()["calls"][0]["priority"], "high")

    def test_close_call_asks_the_separating_question(self):
        self.models.prediction = scores(Cardiology=.40, Pulmonology=.35, ENT=.05)
        self.call("1", COUGH, "1", "2")
        self.assertEqual(self.ids(), ["question-q01", "yes_no_keys"])  # cough: Pulmonology vs Cardiology
        self.turn("1")
        self.assertEqual(self.ids(), ["ask_area"])
        self.turn("উত্তরা"); self.turn("1")
        self.assertEqual(self.reply["booking"]["specialty"], "Pulmonology")
        self.assertEqual(self.record()["followups"][0]["answer"], "yes")

    def test_a_no_answer_points_the_other_way(self):
        self.models.prediction = scores(Cardiology=.35, Pulmonology=.40, ENT=.05)
        self.call("1", COUGH, "1", "2", "2", "উত্তরা", "1")
        self.assertEqual(self.reply["booking"]["specialty"], "Cardiology")

    def test_low_confidence_offers_a_general_doctor_and_says_why(self):
        self.models.prediction = scores(Cardiology=.12, Pulmonology=.11, ENT=.05)
        self.call("1", COUGH, "1", "2")
        self.assertEqual(self.ids(), ["ask_area"])  # no useless question first
        self.turn("মিরপুর")
        self.assertEqual(self.ids()[:2], ["general_first", "specialty-general-medicine"])
        self.turn("1")
        self.assertEqual(self.reply["booking"]["specialty"], "General Medicine")

    def test_unrelated_close_call_offers_a_general_doctor(self):
        self.models.prediction = scores(Urology=.40, Ophthalmology=.38, ENT=.05)
        self.call("1", COUGH, "1", "2")
        self.assertIn("refer_general", [e.get("tool") for e in self.reply["trace"]])

    def test_model_leaning_to_emergency_goes_to_a_general_doctor(self):
        self.models.prediction = scores(Emergency_Medicine=.8, Urology=.08, ENT=.05)
        self.call("1", COUGH, "1", "2", "মিরপুর")
        self.assertIn("general_first", self.ids())

    def test_a_translation_that_lost_the_symptom_is_not_classified(self):
        def run(name, method, text):
            if name == "classifier":
                self.models.texts.append(text)
                return self.models.prediction
            return "It is my cashless."  # what the backup translator really returned
        with patch.object(self.app.state.models, "run", side_effect=run):
            self.call("1", "আমার কাশি হচ্ছে", "1", "2")
        self.assertEqual(self.models.texts, ["I have a cough."])

    def test_model_service_down_hands_over(self):
        self.models.prediction = ServiceError("down", "service_unavailable", 503)
        self.call("1", COUGH, "1", "2")
        self.assertEqual((self.reply["outcome"], self.reply["outcome_reason"]), ("handoff", "service_unavailable"))
        self.models.prediction = ServiceError("quota", "gpu_quota", 429)
        self.call("1", COUGH, "1", "2")
        self.assertEqual((self.reply["outcome_reason"], self.ids()[0]), ("gpu_quota", "service_down"))
        self.models.prediction = RuntimeError("bug")
        self.assertEqual(self.call("1", COUGH, "1", "2")["outcome"], "handoff")

    def test_unknown_area_twice_hands_over(self):
        self.call("1", COUGH, "1", "2", "চাঁদে থাকি")
        self.assertEqual(self.ids(), ["area_again"])
        self.assertEqual(self.turn("জানি না কিছু")["outcome"], "handoff")


class LimitTests(CallCase):
    def test_turn_limit(self):
        self.models.prediction = scores(Cardiology=.40, Pulmonology=.35, ENT=.05)
        self.call("1", COUGH, "5", "1", "5", "2", "1", "5", "উত্তরা")
        self.assertEqual(self.reply["turns"], policy.MAX_TURNS)
        self.assertEqual((self.reply["outcome"], self.reply["outcome_reason"]), ("handoff", "turn_limit"))

    def test_booking_on_the_last_turn_still_counts(self):
        self.models.prediction = scores(Cardiology=.40, Pulmonology=.35, ENT=.05)
        self.call("1", COUGH, "5", "1", "2", "5", "1", "উত্তরা", "1")
        self.assertEqual((self.reply["turns"], self.reply["outcome"]), (policy.MAX_TURNS, "booked"))

    def test_time_limit(self):
        self.call("1", COUGH)
        with patch("time.time", return_value=time.time() + policy.MAX_SECONDS + 1):
            self.turn("1")
        self.assertEqual((self.reply["outcome"], self.reply["outcome_reason"]), ("handoff", "time_limit"))


class ApiTests(CallCase):
    def test_repeated_last_webhook_books_once(self):
        self.call("1", COUGH, "1", "2", "মিরপুর")
        before = self.reply
        first = self.turn("1")
        self.reply = before
        again = self.turn("1")
        self.assertEqual(again["booking"], first["booking"])
        self.assertEqual(len(self.bookings()), 1)

    def test_booking_itself_is_repeat_safe(self):
        self.call("1", COUGH, "1", "2", "মিরপুর")
        before = self.reply
        with patch.object(type(self.app.state.call_log), "save"):  # the first answer was never recorded
            self.turn("1")
            self.reply = before
            self.assertEqual(self.turn("1")["outcome"], "booked")
        self.assertEqual(len(self.bookings()), 1)

    def test_old_token_cannot_erase_an_urgent_call(self):
        self.call("1", COUGH)
        old = self.reply
        self.turn(CHEST)
        self.reply = old
        self.turn("1")
        self.assertEqual(self.record()["outcome"], "urgent")

    def test_token_cannot_be_changed(self):
        self.call("1")
        body, signature = self.reply["call_token"].rsplit(".", 1)
        for token in (body[:-2] + "AA." + signature, "nonsense", "", "বাংলা.বাংলা", TokenSigner("other").pack(CallState(phone="01700000000"))):
            reply = self.client.post("/api/voice/turn", data={"call_token": token, "digit": "1"})
            self.assertIn(reply.status_code, (400, 422), token[:20])

    def test_a_signed_but_broken_token_is_refused(self):
        import base64, zlib
        signer = TokenSigner("key")
        for raw in (b"{}", b"[1]", b"not json", b'{"phone":"x","unknown":1}', b" " * 5_000_000):
            body = base64.urlsafe_b64encode(zlib.compress(raw)).decode()
            with self.assertRaises(ServiceError):
                signer.unpack(f"{body}.{signer._sign(body)}")

    def test_bad_requests(self):
        self.assertEqual(self.client.post("/api/voice/start", json={"phone": "999"}).status_code, 422)
        self.call("1")
        token = self.reply["call_token"]
        for data in ({}, {"digit": "1", "text": "x"}, {"digit": "12"}, {"digit": "a"}, {"text": "x" * 601}):
            self.assertEqual(self.client.post("/api/voice/turn", data={"call_token": token, **data}).status_code, 422, data)
        bad = self.client.post("/api/voice/turn", data={"call_token": token}, files={"file": ("a.exe", b"x")})
        self.assertEqual(bad.status_code, 415)
        cross = self.client.post("/api/voice/start", json={"phone": "01700000000"}, headers={"Origin": "https://evil.example"})
        self.assertEqual(cross.status_code, 403)

    def test_hang_up_is_logged_but_not_queued(self):
        self.call("1", COUGH)
        self.assertEqual(self.client.post("/api/voice/end", json={"call_token": self.reply["call_token"]}).json()["outcome"], "hangup")
        self.assertEqual(self.record()["outcome"], "hangup")
        self.assertEqual(self.client.get("/api/voice/reviews", headers=CODE).json()["calls"], [])

    def test_hang_up_after_urgent_stays_in_the_queue(self):
        self.call("1", CHEST)
        self.client.post("/api/voice/end", json={"call_token": self.reply["call_token"]})
        self.assertEqual(len(self.client.get("/api/voice/reviews", headers=CODE).json()["calls"]), 1)

    def test_review_queue_needs_its_own_code_and_can_be_cleared(self):
        self.call("1", CHEST)
        self.assertEqual(self.client.get("/api/voice/reviews").status_code, 401)
        self.assertEqual(self.client.get("/api/voice/reviews", headers={"X-Review-Code": "partner-code"}).status_code, 401)
        done = self.client.post(f"/api/voice/reviews/{self.reply['call_id']}/done", headers=CODE)
        self.assertEqual(done.status_code, 200)
        self.assertEqual(self.client.get("/api/voice/reviews", headers=CODE).json()["calls"], [])
        self.assertEqual(self.client.post("/api/voice/reviews/..%2f..%2fx/done", headers=CODE).status_code, 404)

    def test_audit_has_every_turn(self):
        self.call("1", COUGH, "1", "2", "মিরপুর", "1")
        audit = self.record()["audit"]
        self.assertEqual([e["turn"] for e in audit if e["event"] == "caller"], [1, 2, 3, 4, 5])
        tools = [e["tool"] for e in audit if e["event"] == "tool"]
        self.assertEqual(tools, ["confirm", "ask_danger_signs", "classify", "find_hospital", "find_hospital", "get_slots", "book", "send_sms"])

    def test_pages_and_health(self):
        self.assertEqual(self.client.get("/call").status_code, 200)
        self.assertEqual(self.client.get("/api/health").json()["call_agent"]["planner"], "rules")


class DemoModeTests(CallCase):
    mode = "demo"

    def test_demo_books_nothing_and_says_so(self):
        self.call("1", COUGH, "1", "2", "মিরপুর", "1")
        self.assertEqual(self.reply["outcome"], "booked")
        self.assertIn("booked_demo", self.ids())
        self.assertNotIn("booked", self.ids())
        self.assertEqual(sorted(p.name for p in self.data.iterdir()), ["demo_doctors.csv", "provided_model_labels.json"])
        self.assertEqual(self.client.get("/api/voice/reviews", headers=CODE).status_code, 503)

    def test_phone_number_is_masked_in_the_log(self):
        logging.disable(logging.NOTSET)
        with self.assertLogs("backend.app.services.sms", "INFO") as logs:
            self.call("1", COUGH, "1", "2", "মিরপুর", "1")
        self.assertNotIn("01700000000", "".join(logs.output))


class VoiceTests(CallCase):
    def say(self, content=b"fixture", name="voice.wav"):
        reply = self.client.post("/api/voice/turn", data={"call_token": self.reply["call_token"]}, files={"file": (name, content)})
        self.assertEqual(reply.status_code, 200, reply.text)
        self.reply = reply.json()
        return self.reply

    def test_recording_is_heard_in_both_languages_and_deleted(self):
        seen = []
        def listen(name, method, path):
            self.assertTrue(Path(path).is_file()); seen.append((method, path))
            return {"english": "I have a cough", "bangla": COUGH}
        self.call("1")
        with patch.object(self.app.state.models, "run", side_effect=listen):
            self.say()
        self.assertIn("symptom-cough", self.ids())
        self.assertEqual(seen[0][0], "transcribe_both")
        self.assertFalse(Path(seen[0][1]).exists())

    def test_unclear_recordings_are_failed_attempts(self):
        self.models.speech = ServiceError("unclear", "unclear_audio")
        self.call("1")
        self.assertEqual((self.say()["stage"], self.ids()), ("problem", ["ask_again"]))
        self.assertEqual(self.say()["outcome"], "handoff")

    def test_speech_service_down_hands_over_at_once(self):
        self.models.speech = ServiceError("down", "service_unavailable", 503)
        self.call("1")
        self.assertEqual(self.say()["outcome_reason"], "speech_unavailable")
        self.assertEqual(self.record()["outcome"], "handoff")

    def test_phone_audio_is_resampled_from_8_to_16_khz(self):
        try:
            import av, numpy as np
        except ImportError:
            self.skipTest("PyAV is not installed")
        from backend.app.services.speech import decode_bounded_audio
        tone = (np.sin(2 * np.pi * 440 * np.arange(16000) / 8000) * 12000).astype("<i2")
        path = self.data / "phone.wav"
        with wave.open(str(path), "wb") as out:
            out.setnchannels(1); out.setsampwidth(2); out.setframerate(8000); out.writeframes(tone.tobytes())
        audio = decode_bounded_audio(str(path), 60)
        self.assertAlmostEqual(len(audio) / 16000, 2.0, delta=.05)
        peak = np.argmax(np.abs(np.fft.rfft(audio))) * 16000 / len(audio)
        self.assertAlmostEqual(peak, 440, delta=5)


class PlannerTests(CallCase):
    def setUp(self):
        super().setUp()
        self.planner = self.app.state.call_agent.planner = Planner("https://example.invalid/chat", "key")
        self.models.prediction = scores(Cardiology=.45, Pulmonology=.25, ENT=.05)  # clear, but not sure: a real choice

    def decide(self, answer):
        with patch.object(Planner, "_ask", side_effect=answer if isinstance(answer, Exception) else [answer] * 3) as ask:
            self.call("1", COUGH, "1", "2")
        self.asked = ask.call_count
        return self.reply

    def source(self):
        return [e["decided_by"] for e in self.reply["trace"] if e["event"] == "tool"][-1]

    def test_llm_choice_is_used(self):
        self.decide({"tool": "ask_followup", "args": {"question_id": "q02"}})
        self.assertEqual((self.ids()[0], self.source(), self.asked), ("question-q02", "llm", 1))
        self.decide({"tool": "find_hospital", "args": {}})
        self.assertEqual(self.ids(), ["ask_area"])

    def test_llm_may_escalate_or_hand_over(self):
        self.assertEqual(self.decide({"tool": "escalate_999", "args": {}})["outcome"], "urgent")
        self.assertEqual(self.decide({"tool": "handoff_human", "args": {"reason": "caller_needs_person"}})["outcome_reason"], "caller_needs_person")

    def test_unsafe_or_broken_answers_fall_back_to_rules(self):
        for bad in ({"tool": "book", "args": {}}, {"tool": "send_sms"}, {"tool": "ask_followup", "args": {"question_id": "q99"}},
                    {"say": "You are fine"}, [], None, "text", {"tool": "find_hospital", "args": "x"}, TimeoutError(), PlannerError("status 429")):
            self.decide(bad)
            self.assertEqual((self.ids(), self.source()), (["ask_area"], "rules_fallback"), bad)
            self.assertEqual(self.bookings(), [])

    def test_words_from_the_llm_are_never_spoken(self):
        self.decide({"tool": "handoff_human", "args": {"reason": "You have cancer", "say": "You have cancer"}})
        self.assertNotIn("cancer", json.dumps(self.reply))

    def test_request_has_no_phone_number(self):
        sent = {}
        class Reply:
            status_code = 200
            def json(self): return {"choices": [{"message": {"content": '```json\n{"tool":"find_hospital","args":{}}\n```'}}]}
        def post(url, **kwargs):
            sent.update(kwargs); return Reply()
        with patch("httpx.post", post):
            self.call("1", COUGH, "1", "2")
        self.assertEqual(self.source(), "llm")
        self.assertEqual(sent["json"]["temperature"], 0)
        self.assertNotIn("01700000000", json.dumps(sent["json"]))
        self.assertIn("cough", sent["json"]["messages"][1]["content"])


class PolicyTests(unittest.TestCase):
    def test_booking_needs_the_whole_path(self):
        base = dict(phone="01700000000", consented=True, stage="offer")
        clear = [["Pulmonology", .8], ["ENT", .05]]
        for state in (CallState(**base), CallState(**base, symptoms_confirmed=True), CallState(**base, symptoms_confirmed=True, danger_signs=False),
                      CallState(**base, symptoms_confirmed=True, danger_signs=False, scores=clear),
                      CallState(**base, symptoms_confirmed=True, danger_signs=False, scores=clear, specialty="Pulmonology", doctors=["x"], offers=[["x", "y"]]),
                      CallState(**base, danger_signs=False, scores=clear, offer_accepted=True)):
            self.assertNotIn("book", policy.allowed_tools(state, True))
        ready = CallState(**base, symptoms_confirmed=True, danger_signs=False, scores=clear, specialty="Pulmonology", offer_accepted=True)
        self.assertEqual(policy.allowed_tools(ready, True), ["book"])
        ready.consented = False
        self.assertNotIn("book", policy.allowed_tools(ready, True))


class CatalogueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.symptoms, cls.questions, cls.places = Symptoms(DATA), Questions(DATA), Places(DATA)

    def test_question_bank_is_well_formed(self):
        labels = set(phrases.SPECIALTY_BN)
        self.assertGreaterEqual(len(self.questions.items), 40)
        for q in self.questions.items.values():
            self.assertLessEqual({q["specialty_yes"], q["specialty_no"]}, labels, q["question_id"])
            self.assertNotEqual(q["specialty_yes"], q["specialty_no"])
            self.assertTrue(all(q.values()), q["question_id"])

    def test_bangla_symptoms_and_denials(self):
        for text, expected in ((COUGH, ["cough"]), ("জ্বর আর কাশি", ["fever", "cough"]), ("জ্বর নেই, কাশি আছে", ["cough"]),
                               ("হাঁটুতে ব্যথা", ["knee_pain"]), ("প্রস্রাবে জ্বালাপোড়া করে", ["urine_burn", "urine_other"]),
                               ("পেটে খুব ব্যথা আর বমি", ["stomach_pain", "vomiting"]), ("আজ আবহাওয়া ভালো", [])):
            self.assertEqual(self.symptoms.match(text, ""), expected, text)
        self.assertEqual(self.symptoms.match("", "I have no fever but I cough"), ["cough"])

    def test_everyday_wordings_are_understood(self):
        """evaluation/symptom_phrases.csv: add every wording a caller had rejected here before fixing the word list."""
        import csv
        with (ROOT / "evaluation/symptom_phrases.csv").open(encoding="utf-8") as stream:
            for row in csv.DictReader(stream):
                text, bangla = row["text"], row["text"][0] >= "\u0980"
                found = self.symptoms.match(text if bangla else "", "" if bangla else text) or check_utterance(text, text)
                self.assertEqual(bool(found), row["symptom"] == "yes", text)

    def test_pain_belongs_to_its_own_body_part(self):
        for text, expected in (("My head is fine but my knee hurts", ["knee_pain"]), ("I have no headache but my stomach aches", ["stomach_pain"]),
                               ("There is a lot of pain in my waist", ["back_pain"]), ("I have a problem with my stomach", ["stomach_general"])):
            self.assertEqual(self.symptoms.match("", text), expected, text)

    def test_places(self):
        for text, expected in (("মিরপুরে থাকি", "Mirpur"), ("মিরপুর ১০", "Mirpur 10"), ("আমি সিরাজগঞ্জের", "Sirajganj"), ("উত্তরা, ঢাকা", "Uttara"),
                               ("ঢাকা", "Dhaka"), ("বানানী", "Banani"), ("কুমিল্লা জেলা", "Cumilla")):
            self.assertEqual((self.places.find(text) or {}).get("name_en"), expected, text)
        self.assertEqual(self.places.find("", "I live in Comilla")["name_en"], "Cumilla")
        self.assertIsNone(self.places.find("জানি না", "I do not know"))

    def test_every_spoken_name_is_in_bangla(self):
        import csv
        with (DATA / "demo_doctors.csv").open(encoding="utf-8") as stream:
            rows = list(csv.DictReader(stream))
        self.places.add_doctor_areas([{**r} for r in rows])
        for row in rows:
            line = phrases.text_bn(phrases.doctor_name(row["doctor_name"]) + phrases.chamber(row, self.places.area_bn[row["area"]]) + [phrases.specialty(row["specialty"])])
            self.assertNotRegex(line, "[A-Za-z0-9]", row["doctor_name"])

    def test_every_line_has_a_clip(self):
        clips = {p.stem for p in (ROOT / "frontend/audio/bn").glob("*.mp3")}
        import runpy
        needed = set(runpy.run_path(str(ROOT / "scripts/make_call_clips.py"), run_name="clips")["all_parts"]())
        self.assertEqual(needed - clips, set(), "run scripts/make_call_clips.py --voice DIR")

    def test_clock(self):
        for value, text in ((( 9, 0), "সকাল নয়টা"), ((10, 30), "সকাল সাড়ে দশটা"), ((12, 0), "দুপুর বারোটা"), ((13, 30), "দুপুর দেড়টা"),
                            ((17, 0), "বিকাল পাঁচটা"), ((18, 30), "সন্ধ্যা সাড়ে ছয়টা"), ((20, 0), "রাত আটটা")):
            self.assertEqual(phrases.clock_bn(*value), text)


if __name__ == "__main__":
    unittest.main()
