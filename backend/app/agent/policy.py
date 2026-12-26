"""What the agent may do next. The planner proposes, this layer decides.

- `allowed_tools` is the only list a planner (LLM or rules) can pick from.
- Turn and time limits end in a hand-off to a person, never in a guess.
"""
from __future__ import annotations

import time

from .state import CallState

MAX_TURNS = 8
MAX_SECONDS = 300
MAX_FAILURES = 2
MAX_FOLLOWUPS = 2
# Scores are uncalibrated model scores. Same meaning as in safety.py: the best specialty needs a
# clear score of its own and a clear lead over the next one.
CLEAR_SCORE = 0.30
CLEAR_LEAD = 0.15
# Above this, a follow-up question cannot help enough to be worth a turn.
SURE_SCORE = 0.50

# Below this for the top two together, no answer could make one of them clear.
WORTH_ASKING = 0.40


def is_clear(scores) -> bool:
    if not scores:
        return False
    best, second = scores[0][1], scores[1][1] if len(scores) > 1 else 0.0
    return round(best, 4) >= CLEAR_SCORE and round(best - second, 4) >= CLEAR_LEAD


def allowed_tools(state: CallState, has_question: bool) -> list[str]:
    """Tools allowed in this state. The first one is what the rules would pick."""
    if not state.open:
        return []
    if not state.consented:
        return ["handoff_human"]
    if not state.symptoms_confirmed:
        return ["confirm"]
    if state.danger_signs is None:
        return ["ask_danger_signs"]
    if state.scores is None:
        return ["classify"]
    if state.booking:
        return ["send_sms"]
    if state.offer_accepted:
        return ["book"]
    if not state.specialty:
        clear = is_clear(state.scores)
        can_ask = has_question and len(state.followups) < MAX_FOLLOWUPS and state.scores[0][1] + state.scores[1][1] >= WORTH_ASKING
        tools = ["find_hospital"] if clear else []
        if can_ask and (not clear or state.scores[0][1] < SURE_SCORE):
            tools.append("ask_followup")
        if not clear:
            tools.append("refer_general")
        return tools + ["handoff_human", "escalate_999"]
    if state.doctors is None:
        return ["find_hospital"]
    return ["get_slots"]


def over_limit(state: CallState) -> str:
    if time.time() - state.started_at > MAX_SECONDS:
        return "time_limit"
    if state.turns > MAX_TURNS:
        return "turn_limit"
    return ""
