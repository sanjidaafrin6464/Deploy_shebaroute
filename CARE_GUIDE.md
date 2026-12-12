# Cited Bangla care guide (RAG)

After ShebaRoute suggests a specialist, the result screen shows a short care guide, in Bangla or English. It has four parts:

- **Get care now if**: warning signs that mean the patient should not wait for the appointment
- **While you wait**: safe self-care
- **Avoid**: what not to do, for example ibuprofen in dengue or butter on a burn
- **Tell or ask your doctor**: what to mention or request at the visit

Every sentence carries a numbered citation to a public health source (WHO fact sheets, plus one NHS page), and the sources are listed with links and dates.

## How it works

```
confirmed English symptoms ──► 1. RETRIEVE ──► 2. WRITE ──► 3. GUARD ──► cited guide (EN + BN)
        + suggested specialty     BM25 over       extractive     no match → "ask your doctor"
                                  26 topics /     (default) or   no doses, every sentence cited,
                                  80 passages     LLM (optional) urgent rules still come first
```

1. **Retrieve** (`backend/app/care_guide.py`, `Retriever`)
   - BM25 search over the knowledge base. Symptom keywords count three times, topic titles twice, passage text once.
   - Common phrasings are normalised first, for example "loose motions" → diarrhoea, "burning when I pee" → dysuria, "pain behind my eyes".
   - Negated symptoms are ignored ("no fever but itchy skin" keeps only the itch). A negation stops at punctuation and at "but".
   - Topics that fit the specialty the classifier suggested get a ×1.5 boost. Other topics get ×0.5, so they need much stronger word evidence.
   - A topic is used only if it has real evidence (two specific symptom terms, or one anchor phrase such as "chest pain" or "yellow eyes") and a score of at least 5.0. Otherwise the patient sees "no matching guidance, please ask your doctor" instead of a guess.
2. **Write**
   - **Extractive (default, no API key):** shows the retrieved passages as written, sorted by how many of the patient's words they share. Each passage already exists in English and Bangla, so nothing is generated and nothing can be invented.
   - **LLM (optional):** any OpenAI-compatible chat endpoint can rewrite the retrieved passages for this patient. It only sees the retrieved passages and must return JSON in which every sentence cites passage ids. `LLMWriter.validate` drops any sentence that:
     - cites nothing, or cites an id it wasn't given
     - contains a dose, frequency or pill count
     - draws less than 60% of its words from the cited passages and the patient's own description

     If nothing survives, or the call fails, the extractive guide is shown instead.
3. **Guard**
   - Doses are blocked both in the knowledge base (checked when it loads) and in LLM output.
   - The existing urgent-symptom rules (`safety.py`) still raise the red alert. The guide never replaces them.

The page shows **why** a guide was chosen ("Matched because you mentioned: fever, pain behind the eyes, rash") and **how** it was written ("Each sentence comes from the sources above, not from an AI writing freely").

## API

`POST /api/care-guide`

```json
{"english_symptoms": "High fever with pain behind my eyes and a rash", "specialty": "Emergency Medicine", "urgency": ""}
```

The response contains:
- `status`: `ok` or `no_guidance`
- `mode`: `extractive` or `llm`
- `topics`: with their scores and matched words
- `sections[]`: each item has `text_en`, `text_bn` and `citations`
- `sources[]`: with `n`, `title`, `publisher`, `date` and `url`
- the notices

The endpoint uses no ML model, so it runs on Vercel next to the rest of the API. `/api/health` reports it under `care_guide`.

## Turning on the LLM writer

Set these environment variables, in `.env` locally or in the Vercel project settings:

```
CARE_GUIDE_LLM_URL=https://api.openai.com/v1/chat/completions   # or any OpenAI-compatible endpoint (Groq, Together, Gemini's OpenAI endpoint, a local Ollama)
CARE_GUIDE_LLM_KEY=...
CARE_GUIDE_LLM_MODEL=gpt-4o-mini
```

Leave them empty to keep the extractive writer.

## Evaluation

Run `python scripts/evaluate_care_guide.py`. Results are saved to `evaluation/care_guide_results.json`.

| Check | Result |
|---|---|
| Retrieval test: right topic first (26 hand-written descriptions) | **100%** |
| Retrieval test: guidance wrongly given to off-topic or negated descriptions (4) | **0%** |
| 140-sentence specialty test set: descriptions that get a guide | 42.9% |
| … top topic belongs to the true specialty, using the specialty the app showed | **91.7%** |
| … using the true specialty | 98.3% |
| … with no specialty at all | 87.5% |
| Shown sentences that are cited and dose-free (588 checked) | **100%** |

**Honest caveats:**
- The retrieval test queries were written by the same person who tuned the retriever. Some phrasings, such as "a snake bit", "had a fit" and "bleeding gums", were added after the first run missed them. A fresh set written by others would be stronger evidence.
- **Coverage is 43%** because the knowledge base has 26 topics. Many test sentences are about conditions it doesn't cover yet: sinus problems, sore throat, thyroid, acid reflux, injuries, kidney stones, conjunctivitis. Those patients see "no matching guidance", which is the safe outcome. Adding topics is the main way to raise coverage.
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
