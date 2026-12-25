# Cited Bangla care guide (RAG)

After ShebaRoute suggests a specialist, the result screen shows a short care guide, in Bangla or English. It has four parts:

- **Get care now if**: warning signs that mean the patient should not wait for the appointment
- **While you wait**: safe self-care
- **Avoid**: what not to do, for example ibuprofen in dengue or butter on a burn
- **Tell or ask your doctor**: what to mention or request at the visit

Every sentence carries a numbered citation to a public health source (WHO fact sheets, plus one NHS page), and the sources are listed with links and dates.

**The guide never names a disease or condition.** ShebaRoute suggests which specialist to see; it does not diagnose. The guide describes only warning signs and actions ("If the fever goes down but the gums bleed, go to a hospital"). A condition name appears only if the patient used that word themselves ("I have diabetes"). Sources are shown by publisher and a neutral label ("Public health fact sheet · World Health Organization"), because their titles often name a condition.

## How it works

```
confirmed English symptoms ──► 1. RETRIEVE ──► 2. GENERATE ──► 3. VERIFY ──► cited guide (EN + BN)
        + suggested specialty     BM25 over       LLM writes      every sentence cited and supported,
                                  26 topics /     from retrieved  no doses, no condition names;
                                  80 passages     passages only   no match / no LLM → no guide
```

1. **Retrieve** (`backend/app/care_guide.py`, `Retriever`)
   - BM25 search over the knowledge base. Symptom keywords count three times, topic titles twice, passage text once.
   - Common phrasings are normalised first, for example "loose motions" → diarrhoea, "burning when I pee" → dysuria, "pain behind my eyes".
   - Negated symptoms are ignored ("no fever but itchy skin" keeps only the itch). A negation stops at punctuation and at "but".
   - Topics that fit the specialty the classifier suggested get a ×1.5 boost. Other topics get ×0.5, so they need much stronger word evidence.
   - A topic is used only if it has real evidence (two specific symptom terms, or one anchor phrase such as "chest pain" or "yellow eyes") and a score of at least 5.0. Otherwise the patient sees "no matching guidance, please ask your doctor" instead of a guess.
2. **Generate** (`LLMWriter`): an LLM (Groq's `openai/gpt-oss-120b` by default, or any OpenAI-compatible chat endpoint) receives only the retrieved passages and the patient's description. It writes the guide in English and Bangla and returns JSON in which every sentence cites passage ids.
3. **Verify** (`LLMWriter.validate`): a sentence is dropped if it
   - cites nothing, or cites an id it wasn't given
   - contains a dose, frequency or pill count
   - names a disease or condition, in English or Bangla, that the patient didn't mention themselves
   - draws less than 60% of its words from the cited passages and the patient's own description

   If nothing relevant is retrieved, the patient sees "no matching guidance, please ask your doctor". If the LLM isn't configured, fails or hits a rate limit, no guide is shown ("The care guide isn't available right now"). The knowledge-base passages are never shown to patients directly. The existing urgent-symptom rules (`safety.py`) still raise the red alert either way.

The page shows **why** a guide was chosen ("Matched because you mentioned: fever, pain behind the eyes, rash") and **how** it was written ("Written for you by AI from the sources above. Every sentence was checked against its source").

## API

`POST /api/care-guide`

```json
{"english_symptoms": "High fever with pain behind my eyes and a rash", "specialty": "Emergency Medicine", "urgency": ""}
```

The response contains:
- `status`: `ok`, `no_guidance` (nothing relevant retrieved) or `unavailable` (LLM not configured or failed)
- `topics`: internal topic ids and scores, for debugging only and not shown to patients
- `retrieval.matched_words`: the patient's words that matched
- `sections[]`: each item has `text_en`, `text_bn` and `citations`
- `sources[]`: with `n`, `publisher`, `label_en`, `label_bn`, `date` and `url`
- the notices

Retrieval runs locally with no ML model, and generation is one HTTPS call, so it runs on Vercel next to the rest of the API. `/api/health` reports it under `care_guide`: `ready`, or `not_configured` when no LLM key is set.

## Setting up the LLM (required for the guide)

Set these environment variables, in `.env` locally or in the Vercel project settings. Never put the key in the code, because the repository is public.

```
CARE_GUIDE_LLM_URL=https://api.groq.com/openai/v1/chat/completions   # or any OpenAI-compatible endpoint
CARE_GUIDE_LLM_KEY=...                                                # Groq free plan: no card needed
CARE_GUIDE_LLM_MODEL=openai/gpt-oss-120b
```

On Groq's free plan this model is rate-limited, to about 8K tokens a minute, which is roughly 2–3 guides a minute. When a limit is hit, the guide is simply not shown for that request.

## Evaluation

Run `python scripts/evaluate_care_guide.py`. Results are saved to `evaluation/care_guide_results.json`. This measures the retrieval step and the knowledge base, with no API key needed. The generation step is checked on every call by the validator, and `tests/test_care_guide.py` covers it: uncited, unsupported, dosed and condition-naming sentences are all dropped.

| Check | Result |
|---|---|
| Retrieval test: right topic first (26 hand-written descriptions) | **100%** |
| Retrieval test: guidance wrongly given to off-topic or negated descriptions (4) | **0%** |
| 140-sentence specialty test set: descriptions that get a guide | 42.9% |
| … top topic belongs to the true specialty, using the specialty the app showed | **91.7%** |
| … using the true specialty | 98.3% |
| … with no specialty at all | 87.5% |
| Knowledge-base passages that are bilingual, cited and dose-free | **80 / 80** |

**Honest caveats:**
- The retrieval test queries were written by the same person who tuned the retriever. Some phrasings, such as "a snake bit", "had a fit" and "bleeding gums", were added after the first run missed them. A fresh set written by others would be stronger evidence.
- **Coverage is 43%** because the knowledge base has 26 topics. Many test sentences are about conditions it doesn't cover yet: sinus problems, sore throat, thyroid, acid reflux, injuries, kidney stones, conjunctivitis. Those patients see "no matching guidance", which is the safe outcome.
- **The LLM's answers haven't been measured at scale.** The validator removes unsafe sentences, but a clinician should review a sample of real outputs before patients rely on them. Adding topics is the main way to raise coverage.
- **Translation:** the Bangla passages were written alongside the English. They should be reviewed by a native speaker, and the medical content by a clinician, before real patients rely on them.

## Adding or updating a topic

Edit `backend/data/care_guide/knowledge_base.json`:

1. Add the source under `sources`, with its title, publisher, date and URL.
2. Add a topic with:
   - `specialties`: one or more of the 14 model labels
   - `symptoms`: retrieval keywords, never shown to patients
   - `anchors`: comma-separated phrases strong enough on their own
   - `passages`: each with a `section` (`warning`, `self_care`, `avoid` or `ask`), `en` and `bn`
3. Paraphrase only what the source says. Never include doses: loading fails if a passage contains one.
4. Run `python -m unittest tests.test_care_guide` and `python scripts/evaluate_care_guide.py`.

Good next sources are the Bangladesh DGHS national guidelines, for example dengue case management, and IEDCR outbreak bulletins.

## Library update (2026-12-25)

46 topics were added from NHS pages (Open Government Licence v3.0), for a total of 72 topics, 247 passages and 71 sources. They cover heart rhythm and swelling, dizziness and fainting, skin, ear-nose-throat, emergencies (severe allergy, poisoning, head injury, heavy bleeding), hormones, stomach and bowel, mental health (voices, repeated actions, grief), nerves, unexplained weight loss, mouth sores, coughing blood, and eyes. Passages name no condition and give no doses, and every one has English and Bangla. Bones and joints, breathing, and urine topics are not written yet.

Coverage (share of descriptions that get a guide):
- The 140-sentence specialty test set went from 43% to 77–82%. The search was not tuned on these sentences, but the new topics were chosen to fill the gaps they showed.
- On `evaluation/care_guide_heldout.csv`, 63 new sentences written before the topics, coverage went from 11% to 71%. Its misses are the unwritten groups above, plus sentences that correctly get nothing (a broken tooth, wanting to lose weight).
- The retrieval test is unchanged: hit@1 is 100%, and no guidance is given for off-topic text.

Two fixes:
- "burning when I urinate" now matches.
- The Bangla blocklist no longer matches বাত (a word for joint pain) inside বাতাস (air).
