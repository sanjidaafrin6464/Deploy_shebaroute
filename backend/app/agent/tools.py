"""What the agent can do. Each tool changes the call state and returns the line to speak, or
None when the agent should go straight on to its next step."""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as WaitTimeout
from datetime import datetime, timedelta

from ..errors import ServiceError
from ..safety import check_utterance
from ..services.appointments import TZ
from ..services.places import distance_km
from . import phrases
from .catalogue import average_scores, specialist_scores
from .state import AREA, CONFIRM, DANGER, ENDED, FOLLOWUP, OFFER, PROBLEM, URGENT

logger = logging.getLogger(__name__)
CLASSIFY_SECONDS = 45      # a caller will not wait longer; then a person takes over
BUSY_RETRIES = 10
NEAREST_DOCTORS = 3
GENERAL = "General Medicine"
OUTSIDE_DHAKA_KM = 25
# How far one yes/no answer moves the odds between the two specialties it separates.
ANSWER_WEIGHT = 3.0


class Tools:
    def __init__(self, symptoms, questions, places, classify, doctors, appointments, sms):
        self.symptoms, self.questions, self.places = symptoms, questions, places
        self.classifier, self.doctors, self.appointments, self.sms = classify, doctors, appointments, sms
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="call-classify")

    def run(self, state, call):
        return getattr(self, call["tool"])(state, **call["args"])

    # ---- Understanding ------------------------------------------------------------------
    def confirm(self, state):
        if not state.symptoms:
            state.stage = PROBLEM
            return phrases.fixed("ask_again" if state.failures else "ask_problem")
        state.stage = CONFIRM
        named = [phrases.part("symptom-" + s.replace("_", "-"), self.symptoms.items[s]["name_bn"], self.symptoms.items[s]["name_en"])
                 for s in state.symptoms]
        return phrases.fixed("you_said") + phrases.listed(named) + phrases.fixed("confirm_keys")

    def ask_danger_signs(self, state):
        state.stage = DANGER
        return phrases.fixed("danger_question")

    def classify(self, state):
        try:
            predictions = self.pool.submit(lambda: [self._classify_when_free(t) for t in self.model_inputs(state)]).result(timeout=CLASSIFY_SECONDS)
        except WaitTimeout:
            raise ServiceError("The model service is taking too long.", "model_timeout", 504) from None
        for prediction in predictions:
            if (prediction.get("urgent") or {}).get("is_urgent"):
                return self.escalate_999(state, "; ".join(prediction["urgent"].get("reasons", [])) or "model service rules")
        state.scores = average_scores([specialist_scores(p) for p in predictions])
        state.key_words = [w["word"] for w in (predictions[0].get("explanation") or {}).get("words", [])]
        if not state.scores:
            return self.handoff_human(state, "low_confidence")
        return None

    def model_inputs(self, state) -> list[str]:
        """The caller's words, plus the symptoms they confirmed by keypress. The scores are averaged.

        A translation that lost the confirmed symptom ("কাশি" became "my cashless") is left out."""
        named = self.symptoms.english(state.symptoms)
        usable = len(state.english) >= 11 and self.symptoms.match("", state.english)
        general = any(self.symptoms.items[s]["general"] for s in state.symptoms)
        if not usable:
            return [named]
        return [state.english] if general else [state.english, named]

    def _classify_when_free(self, text):
        """The model takes one request at a time: wait a little when it is busy with another caller."""
        for _ in range(BUSY_RETRIES):
            try:
                return self.classifier(text)
            except ServiceError as error:
                if error.code != "busy":
                    raise
                time.sleep(1)
        return self.classifier(text)

    def ask_followup(self, state, question_id):
        question = self.questions.items[question_id]
        state.question, state.stage = question_id, FOLLOWUP
        return [phrases.part("question-" + question_id, question["question_bn"], question["question_en"])] + phrases.fixed("yes_no_keys")

    def answer_followup(self, state, yes: bool):
        """Not a planner tool: applies the caller's keypress to the scores."""
        question = self.questions.items[state.question]
        state.followups.append({"id": question["question_id"], "question": question["question_en"], "answer": "yes" if yes else "no"})
        state.question = ""
        if yes and (rules := check_utterance(question["yes_en"])):
            return self.escalate_999(state, "; ".join(r.reason for r in rules))
        scores = dict(map(tuple, state.scores))
        a, b = question["specialty_yes"], question["specialty_no"]
        total, weight = scores[a] + scores[b], ANSWER_WEIGHT if yes else 1 / ANSWER_WEIGHT
        moved = total * scores[a] * weight / (scores[a] * weight + scores[b]) if total else 0.0
        scores[a], scores[b] = round(moved, 4), round(total - moved, 4)
        state.scores = [[n, s] for n, s in sorted(scores.items(), key=lambda s: -s[1])]
        return None

    # ---- Finding care -------------------------------------------------------------------
    def find_hospital(self, state):
        state.specialty = state.specialty or state.scores[0][0]
        if state.area is None:
            state.stage = AREA
            return phrases.fixed("ask_area")
        here = (state.area["latitude"], state.area["longitude"])
        pool = self.doctors.listing(state.specialty)["doctors"]
        pool = sorted(pool, key=lambda d: (distance_km(*here, d["latitude"], d["longitude"]), d["consultation_fee"]))
        state.doctors = [d["doctor_id"] for d in pool[:NEAREST_DOCTORS]]
        return None

    def refer_general(self, state):
        """No specialty is clear and no danger sign: a general doctor first, and the caller is told why."""
        state.specialty = GENERAL
        return self.find_hospital(state)

    def get_slots(self, state):
        state.offers = []
        for doctor_id in state.doctors:
            free = [s["starts_at"] for s in self.appointments.availability(doctor_id)["slots"] if s["available"]]
            if free:
                state.offers.append([doctor_id, free[0]])
        state.offer = 0
        return self.offer(state)

    def offer(self, state, lead=()):
        """Reads out the current option; hands over when there is none left."""
        if state.offer >= len(state.offers):
            return self.handoff_human(state, "no_suitable_slot")
        state.stage = OFFER
        doctor_id, slot = state.offers[state.offer]
        doctor, say = self.doctors.get(doctor_id), list(lead)
        if state.offer == 0 and not lead:
            say += phrases.fixed("general_first" if state.specialty == GENERAL else "see") + phrases.ending([phrases.specialty(state.specialty)])
            here = (state.area["latitude"], state.area["longitude"])
            if distance_km(*here, doctor["latitude"], doctor["longitude"]) > OUTSIDE_DHAKA_KM:
                say += phrases.fixed("dhaka_only")
        return (say + phrases.ending(phrases.doctor_name(doctor["doctor_name"]), ",", ",") + phrases.listed(self._chamber(doctor))
                + phrases.ending(phrases.when(slot)) + phrases.fixed("offer_keys"))

    def _chamber(self, doctor):
        return phrases.chamber(doctor, self.places.area_bn.get(doctor["area"], doctor["area"]))

    # ---- Acting -------------------------------------------------------------------------
    def book(self, state):
        doctor_id, slot = state.offers[state.offer]
        doctor = self.doctors.get(doctor_id)
        summary = {"english": state.english or self.symptoms.english(state.symptoms), "bangla": state.bangla,
                   "specialty": state.specialty, "urgency": ""}
        try:
            result = self._create(doctor_id, slot, state, summary)
        except ServiceError as error:
            if error.code != "slot_unavailable":
                raise
            state.offer_accepted = False
            state.offer += 1
            return self.offer(state, phrases.fixed("slot_taken"))
        # The serial is the slot's place in the doctor's day.
        day = [s["starts_at"] for s in self.appointments.availability(doctor_id)["slots"] if s["starts_at"][:10] == slot[:10]]
        state.booking = {"doctor_id": doctor_id, "doctor_name": doctor["doctor_name"], "specialty": state.specialty, "slot": slot,
                         "chamber": doctor["fictional_hospital_name"], "address": doctor["fictional_hospital_address"],
                         "serial": day.index(slot) + 1, "saved": result.get("persisted", True),
                         "appointment_id": result["appointment"].get("appointment_id", "")}
        return None

    def _create(self, doctor_id, slot, state, summary):
        # The call id is the owner, so a repeated webhook finds its own booking instead of a conflict.
        for made in self.appointments.mine(state.call_id)["appointments"]:
            if made["doctor_id"] == doctor_id and made["slot"] == slot and made["status"] != "cancelled":
                return {"appointment": made}
        for attempt in (1, 2):
            try:
                return self.appointments.create(doctor_id, slot, "Phone caller", state.phone, state.call_id, summary)
            except ServiceError as error:
                if error.code != "storage_conflict" or attempt == 2:
                    raise

    def send_sms(self, state):
        booking = state.booking
        doctor = self.doctors.get(booking["doctor_id"])
        where = phrases.text_bn(phrases.doctor_name(doctor["doctor_name"])) + ", " + ", ".join(p["bn"] for p in self._chamber(doctor))
        at, serial = phrases.text_bn(phrases.when(booking["slot"])), phrases.bn_number(booking["serial"])
        messages = [("confirmation", f"শেবারুট ডেমো: {where}। {at}। সিরিয়াল {serial}। এটি অনুরোধ, হাসপাতাল নিশ্চিত করবে। জরুরি হলে ৯৯৯।", None)]
        remind = datetime.fromisoformat(booking["slot"]).replace(hour=18, minute=0) - timedelta(days=1)
        if remind > datetime.now(TZ):
            messages.append(("reminder", f"শেবারুট ডেমো: মনে করিয়ে দিচ্ছি, আগামীকাল {where}। {at}। সিরিয়াল {serial}।", remind.isoformat()))
        say = phrases.fixed("booked" if booking["saved"] else "booked_demo", "serial") + \
            phrases.ending([phrases.part(f"number-{booking['serial']}", serial, str(booking["serial"]))])
        try:
            state.sms = [self.sms.send(state.phone, text, kind, due) for kind, text, due in messages]
            say += phrases.fixed("sms_coming")
        except Exception:  # the booking stands even if the message does not go out
            logger.exception("Call agent SMS failed")
            state.log("sms_failed")
        self.finish(state, "booked")
        return say + phrases.fixed("worse_999", "goodbye")

    # ---- Stopping -----------------------------------------------------------------------
    def escalate_999(self, state, reason="planner"):
        state.stage, state.outcome, state.outcome_reason = URGENT, "urgent", reason
        return phrases.fixed("urgent")

    def handoff_human(self, state, reason="low_confidence"):
        self.finish(state, "handoff", reason)
        if reason in ("service_unavailable", "speech_unavailable", "gpu_quota"):  # our fault, not the caller's words
            return phrases.fixed("service_down", "worse_999", "goodbye")
        return phrases.fixed("handoff", "handoff_demo", "worse_999", "goodbye")

    @staticmethod
    def finish(state, outcome, reason=""):
        state.stage, state.outcome, state.outcome_reason = ENDED, outcome, reason
