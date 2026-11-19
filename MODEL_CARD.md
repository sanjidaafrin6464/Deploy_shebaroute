# ShebaRoute specialty model: model card

## What it does
Takes a patient's symptom description in English (typed, or translated from Bangla text or voice and confirmed by the patient) and suggests which kind of specialist to see. It ranks 14 specialties and returns the top 3.

**It is not a diagnosis and not a triage system.** It suggests a direction for care. Urgent warning signs are handled by separate, explainable rules (below), not by the model.

## Model
- **Architecture:** BiomedBERT (BERT-base, 12 layers, 110M parameters, uncased biomedical vocabulary) with a 14-class classification head.
- **Input:** English text, up to 256 tokens (the app warns if longer).
- **Output:** a score per specialty (softmax). Scores are uncalibrated: 0.8 does not mean an 80% chance.
- **Runs on:** CPU in the app, about 0.1 s per prediction, including the word explanation.
- **Files:** `backend/models/speciality_biomedbert/` (git-ignored; see `scripts/install_model.py`).

### The 14 specialties
Cardiology, Dermatology, ENT, Emergency Medicine, Endocrinology, Gastroenterology, Mental Health, Neurology, Oncology, Ophthalmology, Orthopedics, Pulmonology, Rheumatology, Urology.

## Training
1. **v2:** BiomedBERT fine-tuned by the team on symptom-to-specialty examples (original training notebook and data kept by the team, not in this repository).
2. **v3:** v2 continued for 3 epochs on 320 extra sentences: 60 Endocrinology (diabetes, thyroid, hormones), which v2 confused with Gastroenterology, plus 20 "replay" sentences for each other specialty so it doesn't forget them. This fixed diabetes but made the model link any weight loss with Endocrinology.
3. **v4 (current):** v2 retrained the same way on `training/finetune_data.csv` with 20 more Oncology sentences about weight loss, swallowing trouble and post-menopausal bleeding (340 sentences in all). Trained on an Apple M2 in 25 seconds (`scripts/finetune.py`, lr 2e-5, batch 8, 3 epochs, seed 42). Labels were not changed.

## Evaluation
**Test set:** `evaluation/test_set.csv`, 140 plain-English patient sentences, 10 per specialty, written in the style a translated Bangla description produces. No sentence is in the training data, and both scripts refuse to run if one is. Near-copies were removed by checking word overlap.

**Honest caveat:** the same team wrote the extra training sentences and the test set, and the v4 Oncology examples were added after the test set showed that weakness. These numbers are therefore likely optimistic. A fresh test set written by doctors or real patients would be stronger evidence.

| | v2 (before) | v3 | **v4 (current)** |
|---|---|---|---|
| Top-1 accuracy | 56.4% | 74.3% | **78.6%** |
| Top-3 accuracy | 71.4% | 88.6% | **89.3%** |
| Macro-F1 | 0.574 | 0.746 | **0.787** |
| What the app shows, first suggestion correct | 59.3% | 72.9% | **75.7%** |
| Correct specialty among those shown (1 or 2) | 62.9% | 75.7% | **77.9%** |

Per specialty, v4 (precision / recall):

| Specialty | Precision | Recall | | Specialty | Precision | Recall |
|---|---|---|---|---|---|---|
| Cardiology | 0.86 | 0.60 | | Neurology | 0.88 | 0.70 |
| Dermatology | 1.00 | 0.90 | | Oncology | 0.69 | 0.90 |
| ENT | 0.64 | 0.90 | | Ophthalmology | 0.75 | 0.90 |
| Emergency Medicine | 0.75 | 0.60 | | Orthopedics | 0.77 | 1.00 |
| Endocrinology | 0.60 | 0.60 | | Pulmonology | 1.00 | 0.90 |
| Gastroenterology | 1.00 | 0.60 | | Rheumatology | 0.89 | 0.80 |
| Mental Health | 0.64 | 0.70 | | Urology | 0.90 | 0.90 |

Full results, confusion matrix and every prediction: `evaluation/results_v4.json` (and `results_v2.json`, `results_v3.json` for comparison). Reproduce with:

```bash
.venv/bin/python scripts/evaluate_model.py
```

## Known weaknesses
- **Some hormone cases are still missed.** 4 of 10 Endocrinology test cases go elsewhere: frequent urination at night (Urology), weight loss with tremor or a neck swelling (Oncology), bulging eyes (Ophthalmology).
- **Cardiology recall is 60%.** Some heart cases with tiredness or weight words go to Endocrinology.
- **Emergency Medicine recall is 60%.** Accidents, burns and poisoning are sometimes sent to the body part's specialty. The urgent rules catch poisoning and overdoses, but not injuries.
- **Language check:** one long English test sentence was rejected by the "is this English?" check (langid). Short inputs (under 6 words) use a word-list check instead, which is more reliable.
- **Translation quality** (Bangla text through M2M100, voice through Whisper) has not been measured on this test set. Wrong translations lead to wrong specialties, which is why the patient must confirm the English text first.
- **Dialects** (Sylheti, Chittagonian) and children's or elderly people's phrasing are not represented in the test set.

## Safety design
- **Urgent rules before the model** (`backend/app/safety.py`): chest pain, breathing trouble, stroke signs, fainting or seizures, vomiting or passing blood, coughing blood, self-harm thoughts and poisoning show a red "call 999 / go to emergency" alert with the reason in plain words, whatever the model says. Negations such as "no chest pain" are ignored.
- **Model-only Emergency Medicine** shows a softer orange caution instead of an alarm.
- **Show both when unsure:** if the top two specialties score within 0.15, both are shown.
- **Explanations:** the page shows the words that most influenced the model's top answer, found by removing each word and measuring the score drop (`backend/app/explain.py`).
- **Human in the loop:** translations must be reviewed and confirmed before prediction.

## Data and privacy
- Symptom text and translations are not saved. Recorded audio is written to a temporary file and deleted after processing.
- The demo doctors and appointments are fictional; booking requests are stored only for the demo.
- Training and test sentences are synthetic; no patient records were used.
