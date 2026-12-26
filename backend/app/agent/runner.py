"""One caller turn in, one spoken reply out.

Order on every turn: urgent rules, call limits, read the input, then plan -> policy -> tool
until a tool has something to say. Safety always runs before the planner.
"""
from __future__ import annotations

import logging

from ..safety import check_utterance
from . import phrases, policy
from .state import AREA, CONFIRM, CONSENT, DANGER, ENDED, FOLLOWUP, KEYS, OFFER, PROBLEM, SPOKEN, URGENT, CallState

logger = logging.getLogger(__name__)
MAX_STEPS = 8  # tools in a row without speaking; the longest real chain is 3


class CallRunner:
    def __init__(self, tools, planner):
        self.tools, self.planner = tools, planner

    # ---- Entry points -------------------------------------------------------------------
    def start(self, phone: str, area: dict | None = None) -> tuple[CallState, dict]:
        state = CallState(phone=phone, area=area)
        state.log("call_started")
        return state, self._reply(state, phrases.fixed("greeting", "consent"), 0)

    def turn(self, state: CallState, digit: str = "", heard: dict | None = None) -> dict:
        """digit: a keypress. heard: {"bangla", "english", "raw"?} of speech; empty texts mean not understood."""
        seen = len(state.audit)
        try:
            say = self._turn(state, digit, heard)
        except Exception as error:  # a caller never gets silence or an error code: a person takes over
            logger.warning("Call agent handed over after an error.", exc_info=True)
            state.log("error", detail=getattr(error, "code", type(error).__name__))
            say = self.tools.handoff_human(state, "gpu_quota" if getattr(error, "code", "") == "gpu_quota" else "service_unavailable")
        self._log_outcome(state)
        return self._reply(state, say, seen)

    def speech_failed(self, state: CallState, detail: str) -> dict:
        """The speech service itself is down, so asking the caller to repeat would not help."""
        seen = len(state.audit)
        state.log("speech_failed", detail=detail)
        say = self.tools.handoff_human(state, "speech_unavailable")
        self._log_outcome(state)
        return self._reply(state, say, seen)

    @staticmethod
    def _log_outcome(state):
        if state.outcome and not any(e["event"] == "outcome" for e in state.audit):
            state.log("outcome", outcome=state.outcome, reason=state.outcome_reason)

    def hang_up(self, state: CallState):
        if state.stage not in (URGENT, ENDED):
            self.tools.finish(state, "hangup")
            self._log_outcome(state)
        state.stage = ENDED

    # ---- One turn -----------------------------------------------------------------------
    def _turn(self, state, digit, heard):
        if state.stage == CONSENT:
            return self._consent(state, digit)
        if state.stage == URGENT:
            if digit == "9":
                state.log("transfer_999", simulated=True)
                state.stage = ENDED
                return phrases.fixed("connecting_999")
            return phrases.fixed("urgent")
        if state.stage == ENDED:
            return phrases.fixed("goodbye")

        state.turns += 1
        heard = heard or {}
        bangla, english = heard.get("bangla", ""), heard.get("english", "")
        state.log("caller", key=digit) if digit else state.log("caller", bangla=bangla, english=english)

        # 1. Safety first, on every word heard, before limits and before the planner.
        #    "raw" is the transcript before any clean-up, in case the clean-up lost a word.
        rules = check_utterance(english, bangla) + check_utterance("", heard.get("raw", ""))
        if rules:
            state.log("urgent_rule", reasons=[r.reason for r in rules])
            return self.tools.escalate_999(state, rules[0].reason)
        if state.stage == DANGER and digit == "1":
            state.log("urgent_rule", reasons=["Caller pressed 1 to the danger sign question."])
            state.danger_signs = True
            return self.tools.escalate_999(state, "danger sign confirmed by keypress")

        # 2. Limits, then the input, then as many tool steps as it takes to have a reply.
        say = self._limit(state) or self._read(state, digit, bangla, english) or self._plan(state)
        if state.open and state.turns >= policy.MAX_TURNS:
            return self._over(state, "turn_limit")
        return say

    def _limit(self, state):
        reason = policy.over_limit(state)
        return self._over(state, reason) if reason else None

    def _over(self, state, reason):
        state.log("limit", reason=reason)
        return self.tools.handoff_human(state, reason)

    def _consent(self, state, digit):
        # Nothing but a keypress is read here: no words are processed before the caller agrees.
        if digit == "1":
            state.consented, state.failures, state.stage = True, 0, PROBLEM
            state.log("consent", given=True)
            return phrases.fixed("ask_problem")
        state.failures += 1
        if digit == "2" or state.failures >= policy.MAX_FAILURES:
            state.log("consent", given=False)
            self.tools.finish(state, "declined")
            return phrases.fixed("declined")
        return phrases.fixed("press_key", "consent")

    def _failed(self, state, *clips, then=()):
        """One more failed attempt. The second in a row goes to a person."""
        state.failures += 1
        state.log("not_understood", attempt=state.failures)
        if state.failures >= policy.MAX_FAILURES:
            return self.tools.handoff_human(state, "not_understood")
        return phrases.fixed(*clips) + list(then)

    def _read(self, state, digit, bangla, english):
        """Applies the caller's input to the state. Returns a reply only when it could not be used."""
        stage = state.stage
        if stage in SPOKEN:
            if digit:
                return self._failed(state, "please_speak", "ask_problem" if stage == PROBLEM else "ask_area")
            if stage == PROBLEM:
                symptoms = self.tools.symptoms.match(bangla, english)
                if not symptoms:
                    return self._failed(state, "ask_again")
                state.bangla, state.english, state.symptoms = bangla, english, symptoms
                return None  # failures are cleared once the caller confirms what we heard
            area = self.tools.places.find(bangla, english)
            if not area:
                return self._failed(state, "area_again")
            state.area = area
        elif digit not in KEYS[stage]:
            return self._failed(state, "press_key", then=self._question_again(state))
        elif stage == CONFIRM and digit == "2":
            state.bangla, state.english, state.symptoms, state.stage = "", "", [], PROBLEM
            return self._failed(state, "ask_again")
        elif stage == CONFIRM:
            state.symptoms_confirmed = True
        elif stage == DANGER:
            state.danger_signs = False
        elif stage == FOLLOWUP:
            state.failures = 0
            return self.tools.answer_followup(state, digit == "1")
        elif stage == OFFER and digit == "2":
            state.failures, state.offer = 0, state.offer + 1
            return self.tools.offer(state)
        elif stage == OFFER:
            state.offer_accepted = True
        state.failures = 0
        return None

    def _question_again(self, state):
        return {CONFIRM: lambda: self.tools.confirm(state), DANGER: lambda: self.tools.ask_danger_signs(state),
                FOLLOWUP: lambda: self.tools.ask_followup(state, state.question),
                OFFER: lambda: phrases.fixed("offer_keys")}[state.stage]()

    def _plan(self, state):
        for _ in range(MAX_STEPS):
            questions = self.tools.questions.candidates(state)
            allowed = policy.allowed_tools(state, bool(questions))
            call, source = self.planner.choose(state, allowed, questions)
            state.planner[source] = state.planner.get(source, 0) + 1
            state.log("tool", tool=call["tool"], args=call["args"], decided_by=source, allowed=allowed)
            say = self.tools.run(state, call)
            if call["tool"] == "classify" and state.scores:
                state.log("scores", top=state.scores[:3], key_words=state.key_words)
            if say:
                return say
        return self._over(state, "step_limit")

    # ---- Reply --------------------------------------------------------------------------
    @staticmethod
    def _reply(state, say, seen):
        expects = "none" if state.stage == ENDED else "speech" if state.stage in SPOKEN else "keypress"
        return {"call_id": state.call_id, "say": say, "stage": state.stage, "expects": expects, "keys": KEYS.get(state.stage, []),
                "outcome": state.outcome, "outcome_reason": state.outcome_reason, "turns": state.turns, "booking": state.booking,
                "sms": state.sms if state.outcome == "booked" else [], "area": state.area, "trace": state.audit[seen:]}
