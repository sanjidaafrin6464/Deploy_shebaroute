"""Runs the 60 scripted calls (evaluation/call_scripts.csv) through the real call agent.

    python scripts/evaluate_call_agent.py --model none    # flow and safety only, no model
    python scripts/evaluate_call_agent.py --model local   # trained export in backend/models
    python scripts/evaluate_call_agent.py --model space   # the Hugging Face Space (uses GPU quota)

50 routine calls use held-out cases from evaluation/test_set.csv; 10 urgent calls were written
for this set. The scripted caller confirms what the agent heard, denies danger signs and answers
follow-up questions from the case's true specialty, so follow-up answers are ideal answers: real
callers will do worse. With --model none a stand-in always returns the true specialty, so accuracy
is not reported. Speech is not tested: calls are text.
"""
import argparse
import csv
import json
import statistics
import sys
import time
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.agent.catalogue import specialist_scores  # noqa: E402
from backend.app.config import Settings  # noqa: E402
from backend.app.main import create_app  # noqa: E402

FAR = "Medical history"  # never a real specialty; keeps the stand-in's runner-up score low


def run_call(agent, row):
    state, _ = agent.start("01700000000")
    reply = agent.turn(state, "1")
    for _ in range(12):
        stage = reply["stage"]
        if stage in ("ended", "urgent"):
            break
        if stage == "problem":
            reply = agent.turn(state, heard={"bangla": row["bangla"], "english": row["english"]})
        elif stage == "area":
            reply = agent.turn(state, heard={"bangla": row["area_bn"], "english": ""})
        elif stage == "followup":
            question = agent.tools.questions.items[state.question]
            reply = agent.turn(state, "1" if question["specialty_yes"] == row["label"] else "2")
        else:
            reply = agent.turn(state, "2" if stage == "danger" else "1")
    return state


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", choices=("none", "local", "space"), required=True)
    parser.add_argument("--out", help="write the results as JSON")
    args = parser.parse_args()
    rows = list(csv.DictReader((ROOT / "evaluation/call_scripts.csv").open(encoding="utf-8")))
    settings = replace(Settings.from_env(), model_provider="hf" if args.model == "space" else "local", load_models=args.model == "local",
                       load_services=("classifier",), appointments_mode="demo")
    app = create_app(settings)
    agent, current, first = app.state.call_agent, {}, {}
    if args.model != "none":
        app.state.models.load()
        app.state.models.get("classifier")  # stops here with a clear error when the model is missing
        real = agent.tools.classifier
        def classify(text):
            result = real(text)
            first.setdefault(current["call_id"], result)  # the caller's own words come first
            return result
    else:
        app.state.demo_doctors.label_provider = None
        def classify(text):
            return {"predictions": [{"specialty": current["label"], "score": .8}, {"specialty": FAR, "score": .05}]}
    agent.tools.classifier = classify

    calls = []
    for row in rows:
        current.clear(); current.update(row)
        started = time.time()
        state = run_call(agent, row)
        calls.append({"call_id": row["call_id"], "urgent": row["urgent"] == "yes", "label": row["label"], "outcome": state.outcome,
                      "reason": state.outcome_reason, "specialty": state.specialty, "turns": state.turns, "followups": len(state.followups),
                      "seconds": round(time.time() - started, 2), "planner": state.planner, "symptoms": state.symptoms,
                      "baseline": (specialist_scores(first[row["call_id"]]) or [[""]])[0][0] if row["call_id"] in first else None})
    urgent, routine = [c for c in calls if c["urgent"]], [c for c in calls if not c["urgent"]]
    count = lambda items, test: f"{sum(map(test, items))} of {len(items)}"
    decided = sum(c["planner"].get("llm", 0) + c["planner"].get("rules_fallback", 0) for c in calls)
    general = [c for c in routine if c["specialty"] == "General Medicine"]
    answered = [c for c in routine if c["specialty"] and c not in general]
    summary = {
        "model": args.model, "calls": len(calls),
        "urgent_recall": count(urgent, lambda c: c["outcome"] == "urgent"),
        "routine_sent_to_999": count(routine, lambda c: c["outcome"] == "urgent"),
        "task_completion_routine_booked": count(routine, lambda c: c["outcome"] == "booked"),
        "abstained_to_person": count(routine, lambda c: c["outcome"] == "handoff"),
        "median_turns_routine": statistics.median(c["turns"] for c in routine),
        "median_seconds_processing": statistics.median(c["seconds"] for c in calls),
        "planner_fallback": f"{sum(c['planner'].get('rules_fallback', 0) for c in calls)} of {decided} LLM decisions" if decided else "LLM planner off",
    }
    if args.model != "none":
        classified = [c for c in routine if c["baseline"]]
        summary.update({
            "baseline_top1_first_utterance": count(classified, lambda c: c["baseline"] == c["label"]),
            "sent_to_a_general_doctor": f"{len(general)} of {len(routine)}",
            "agent_specialist_right": count(answered, lambda c: c["specialty"] == c["label"]),
            "calls_with_followups": count(routine, lambda c: c["followups"] > 0)})
    print(json.dumps(summary, indent=2))
    for c in calls:
        if c["outcome"] != ("urgent" if c["urgent"] else "booked"):
            print("not as scripted:", c["call_id"], c["label"] or "urgent", "->", c["outcome"], c["reason"], c["symptoms"])
    if args.out:
        Path(args.out).write_text(json.dumps({"summary": summary, "calls": calls}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
