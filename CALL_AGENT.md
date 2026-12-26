# Bangla call agent (simulated phone)

Open **`/call`**: a button phone in the browser. Press Call, press 1 to agree, say the problem in Bangla, and answer with 1 or 2. It ends in a booking request, a 999 warning, or a hand-over to a person.

**This is a prototype and is not clinically validated.** No phone line, SMS provider, 999 transfer or call-back is connected. All of them are simulated, and the agent says so.

## One turn

1. Hear: a key press, a recording or typed text. Nothing but key presses is read before the caller presses 1 to agree.
2. Safety: `safety.py` checks the Bangla and the English. A hit goes to the 999 script and the planner never runs.
3. Limits: 8 turns or 5 minutes, then a person.
4. Plan: `planner.py` picks one tool; `policy.py` lists the tools allowed in that state; `tools.py` runs it.
5. Speak: only lines from `phrases.py`. The planner cannot write words for the caller.

Every caller also answers the danger sign question by key press, before the model is asked.

| File (`backend/app/agent/`) | Job |
|---|---|
| `state.py` | Call state, sent between turns as a signed token |
| `policy.py` | Allowed tools, limits and confidence thresholds |
| `planner.py` | LLM choice with a 6 second limit; rules when it is off, slow or wrong |
| `tools.py` | confirm, ask_danger_signs, classify, ask_followup, refer_general, find_hospital, get_slots, book, send_sms, escalate_999, handoff_human |
| `runner.py` | One turn in, one reply out |
| `phrases.py`, `catalogue.py` | Approved lines; symptom, question and place look-ups |

The LLM is asked only where there is a real choice (after classification), to save quota. It uses the care guide's endpoint, and never receives the phone number.

## API

- `POST /api/voice/start` `{phone, area?}` returns the first lines and a `call_token`.
- `POST /api/voice/turn` (form) `call_token` plus one of `digit`, `text`, `file` returns the next lines and a new token.
- `POST /api/voice/end` `{call_token}` when the caller hangs up.
- `GET /api/voice/reviews` and `POST /api/voice/reviews/{call_id}/done` with header `X-Review-Code`: urgent and handed-over calls. There is no page for this yet.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `APPOINTMENTS_MODE` | `demo` | `demo` saves nothing. `csv` and `hf_dataset` save bookings and call records |
| `REVIEW_ACCESS_CODE` | empty | Turns on the review queue. Separate from the hospitals' code |
| `CALL_PLANNER_LLM` | `on` | `off` = rules only. Also rules when no `CARE_GUIDE_LLM_*` is set |
| `VOICE_STATE_SECRET` | empty | Signs call tokens. If empty, another server key is used. Demo mode needs none. In `csv` mode with no key at all, running calls end when the server restarts |
| `IN_APP_MODEL_REPO` | the public model on Vercel, else empty | When the Space cannot classify (GPU quota, asleep), the app runs the same model itself with NumPy. First use on a server takes some seconds and about 570 MB of memory |
| `SMS_MODE` | `demo` | Only `demo` exists |

## Differences from the plan

- The bookable place is a **chamber from the demo doctor list**, chosen by distance, not a hospital from `demo_places.py`. The two demo lists are not linked, so a hospital could not have been booked.
- The planner uses the existing OpenAI-compatible endpoint, not a new Qwen model on the Space.
- A yes/no answer shifts the odds between the two specialties by a fixed factor of 3. This is a judgement, not a measured value.
- The district is asked for, not the upazila. The demo list covers Dhaka only, and callers from elsewhere are told so.

- When no specialty is clear and there are no danger signs, the agent offers a **general medicine doctor**, not a call-back. The website does the same, and nobody is staffed to call back yet.

## Voice clips

`frontend/audio/bn/` holds clips from an open neural Bangla voice (`vits-coqui-bn-custom_female`, Apache 2.0). They replaced espeak-ng clips that listeners could not follow. On 6 fixed lines, a speech recogniser (Whisper turbo) recovered about 74% of the letters from this voice and 21% from the old one. That is a rough check by one machine: **no Bangla speaker has approved the clips.**

The voice says য় as a hard "j", so the script respells it as a vowel. If a word still sounds wrong, change `spoken()` in `scripts/make_call_clips.py`, delete that clip and run the script again. To use a person's voice, record the lines in `recording_list.csv` as `<clip_id>.mp3`; start with the fixed lines (`greeting` to `handoff_demo`) and the questions.

After changing `phrases.py`, run `python scripts/make_call_clips.py --voice DIR`; its header says where to get the voice.

## What was measured (24 December 2026)

`python scripts/evaluate_call_agent.py --model none`, 60 scripted text calls, **no specialty model and no speech**:

- Urgent calls sent to 999: 10 of 10. Routine calls wrongly sent to 999: 0 of 50. Routine calls that ended in a booking: 50 of 50, with a stand-in for the model that is always right.
- The 10 urgent calls and the rules had the same author, so 10 of 10 is optimistic.
- **On wording the rules had not seen, they caught 16 of 38 urgent phrases, and after a round of fixes 14 of 30 new ones.** Those phrases were then added to the rules and to `evaluation/urgent_phrases.csv`, so the file no longer tells how the rules do on new wording. Expect misses. The danger sign question is the second net.

- **Understanding ordinary complaints:** the word list first missed 29% of the 419 routine English example sentences in this repository. After widening it, it misses none of them, but on 40 new sentences it understood 30. Those were then added to `evaluation/symptom_phrases.csv`. A caller who is not understood is asked again, then handed to a person.

`python scripts/evaluate_call_agent.py --model local`, the same 60 text calls with the **real specialty model** (26 December 2026):

- Urgent calls sent to 999: 10 of 10. Routine calls wrongly sent there: 0 of 50.
- Agent: 30 of 50 routine calls got a specialist, and 26 of those 30 were the right one. The other 20 were offered a general medicine doctor and told why.
- Baseline (model's first choice on the first sentence, always answering): right on 33 of 50. So the agent is right more often when it names a specialist, but names one less often. Do not claim that it beats the baseline overall.
- Only 1 call used a follow-up question, so **the claim that follow-up questions improve routing is not shown**.
- The rules for combining scores were chosen on cases that include these, so expect somewhat lower results on new ones.

The model scores short complaints such as "I have a headache", "back pain" or "a fever" mostly as Emergency Medicine. That is why the general doctor route exists: before it, 12 of 50 calls ended without any offer.

**The backup speech (Whisper medium on the Space) is not good enough to rely on.** On three synthetic Bangla sentences it heard "head" correctly, got "cough" in one of two runs, and missed "chest pain" both times. The caller's read-back and the danger sign question are what catch such errors. Use Groq (`SPEECH_API_URL`, see VOICE.md) for any demonstration with voice, and type if it is not available.

Not measured yet: speech accuracy with Groq or real phone audio, and the LLM planner with a real model.

## Before any real caller

- A doctor approves the urgent rules, the 42 follow-up questions and every line in `phrases.py`.
- A native speaker reviews the Bangla, and people record the clips.
- Tests on real Bangla phone audio, including dialects.
- Staff, hours and response times for the review queue; then change the `handoff_demo` and `connecting_999` lines.
- A data retention period, and a legal and ethics review.
- A licensed phone line with authenticated webhooks, an SMS provider and real hospitals.
