# AI booking assistant (agent)

In Step 3 ("Get care"), **Book with AI** opens a chat. The patient says what suits them, in Bangla or English, for example *"Tomorrow evening near Mirpur, under 1000 taka"*. The assistant searches doctors and free slots itself, shows each step it took, and proposes one appointment. The patient taps **Review and confirm**, which opens the normal booking form with that doctor, date and time already chosen. The patient enters their own name and number and confirms.

## Why it's an agent, not a chatbot

A chatbot answers once. This assistant **plans and acts in a loop**: it decides which tool to call and with which filters, reads the results, and tries again with looser filters if nothing fits, until it can make a proposal.

```
patient request ─► LLM decides ─► find_appointments(specialty, area, fee, date, time of day)
                       ▲                    │ real doctors + free slots
                       └────── reads results ┘   (no match → loosen one filter, search again)
                       │
                       └─► propose_booking(doctor, slot) ─► server checks it's real ─► patient confirms
```

| Tool | What it does | Can it change anything? |
|---|---|---|
| `find_appointments` | Searches the doctor catalogue by specialty, Dhaka area, maximum fee, minimum experience, date, morning/afternoon/evening, sorted by earliest, cheapest or most experienced. Returns up to 4 doctors with their free slots. | No, read-only |
| `propose_booking` | Suggests one doctor and slot, with a one-line reason in English and Bangla. Ends the loop. | No: the patient books it themselves |

Code: `backend/app/booking_agent.py`. API: `POST /api/agent/booking`. UI: `frontend/agent.js`.

## Safety design

- **A human confirms every booking.** The agent has no booking tool. Its proposal only pre-fills the normal form.
- **No made-up doctors or times.** Every proposal is checked against the catalogue and the doctor's offered slots. If the AI invents one, it's told so and must pick from its search results (covered by a test).
- **Urgent cases skip the AI.** If the symptom check flagged an emergency, the assistant replies "call 999 now" without calling the LLM.
- **Symptoms stay private.** Only the suggested specialty and the booking request (when, where, budget) are sent to the LLM, never the symptom description.
- **No medical advice.** The prompt forbids diagnosing or discussing symptoms, and tells the AI to ignore instructions in the patient's message that try to change its rules.
- **Bounded.** At most 5 steps per message, and history is limited to the last 8 plain-text turns.
- **Never breaks the page.** If the rate limit is hit or a call fails, the patient sees "The booking assistant is busy, try again in a minute, or choose a doctor yourself below."

## Setup

It uses the same LLM settings as the care guide: `CARE_GUIDE_LLM_URL`, `CARE_GUIDE_LLM_KEY` and `CARE_GUIDE_LLM_MODEL`, for example Groq with `openai/gpt-oss-120b`, which supports tool calling. Nothing else is needed. `/api/health` shows `booking_agent.status`: `ready` or `not_configured`.

One request uses 2–3 LLM calls of about 1,000–1,500 tokens each. On Groq's free plan (about 8K tokens a minute for this model) that's roughly 2 requests a minute, shared with the care guide.

## Tests

`python -m unittest tests.test_booking_agent` runs 11 tests. A scripted fake LLM plays back answers, so no API key is needed. They cover:
- the search filters and sorting
- search then propose
- rejecting invented doctors and slots, with the agent retrying
- vague requests getting a question
- urgent cases never reaching the LLM
- rate limits handled
- the bounded loop
- the prompt containing the calendar but no symptoms
- the endpoint's validation and same-origin check

**Not yet tested against the real model.** The tests use scripted answers, so try a few real requests after deploying.

## Limits

- The doctors are the fictional demo catalogue: Dhaka only, with no gender or language fields, so the assistant can't search by those.
- Dates are understood from a 14-day calendar given to the model. Requests further ahead get "no slots".
