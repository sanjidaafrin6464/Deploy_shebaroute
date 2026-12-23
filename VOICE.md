# Bangla voice

ShebaRoute takes spoken Bangla on the symptom page and in the AI booking assistant.

## Two speech engines

| | Cloud (optional, faster and larger) | The app's own (default, and the fallback) |
|---|---|---|
| Model | Whisper Large v3 on Groq | Whisper medium, INT8 on CPU (faster-whisper), on the Hugging Face Space |
| Output | The **Bangla words** the patient said, then translated to English by the app's own M2M100 translator | English directly (Whisper's translate task) |
| What the patient checks | "We heard (in Bangla): …" plus the English, before any prediction | The English, plus a Bangla read-back |
| Where the audio goes | **To Groq** (a third party) | Stays on ShebaRoute's own Space |

When the cloud engine is switched on, every recording is tried there first. If Groq fails, is rate-limited, or the format isn't supported, the app quietly uses its own Whisper, so voice keeps working. `/api/health` shows `cloud_speech.status` (`ready` or `not_configured`).

The cloud request asks for **transcription in Bangla** (`language=bn`), not Groq's translation endpoint, which only outputs English. It also sends a short Bangla vocabulary hint (জ্বর, কাশি, বুকে ব্যথা, শ্বাসকষ্ট …) that steers spelling toward common symptom words.

## Switching it on (Vercel → Settings → Environment Variables)

```
SPEECH_API_URL=https://api.groq.com/openai/v1/audio/transcriptions
SPEECH_API_MODEL=whisper-large-v3
# SPEECH_API_KEY is optional: when the care guide already uses Groq (CARE_GUIDE_LLM_URL on api.groq.com),
# its CARE_GUIDE_LLM_KEY is reused. Never put a key in the code: the repository is public.
```

Remove `SPEECH_API_URL` to switch it off. No Hugging Face Space redeploy is needed: the cloud path runs on Vercel and uses the Space's existing translator.

## Privacy

With the cloud engine on, patients' voice recordings, which can describe health problems, are sent to Groq for transcription. Say so in the privacy notice. For a privacy-first deployment, leave it off; the app's own Whisper keeps all audio on ShebaRoute's servers.

## Before relying on it: measure

Record 10–15 team members reading the same known Bangla symptom sentences on a phone. Run each recording through both engines (switch `SPEECH_API_URL` on and off) and count the wrong words against the known text. Keep the engine that gets more words right. Neither engine has been measured on ShebaRoute recordings yet.

## Translation (Bangla ↔ English)

Both directions now use the same LLM as the care guide (`CARE_GUIDE_LLM_*`, e.g. Groq `openai/gpt-oss-120b`):

- **Bangla → English:** typed Bangla, and the Bangla words from cloud speech.
- **English → Bangla read-back:** the "What we understood" line the patient confirms.

The small M2M100 model got symptom words badly wrong in testing. For example, it read back "urine" as নদী ("river") and "chest" as চোখ ("eye").

The LLM is told to translate faithfully: keep every symptom, body part, number, duration and negation, and add nothing. Its output is rejected if any of these hold:
- it's in the wrong script
- it's empty
- its length is far off the source's

When that happens, or when the call fails, M2M100 is used instead. `/api/health` shows `llm_translation.status`. Set `TRANSLATION_LLM=off` to go back to M2M100 only.

**Misheard words:** speech recognition writes Bangla words as they sound. For example, বমি (nausea) can come out as বোমি, which a literal translation turns into "bomb". For cloud speech, the LLM first fixes misheard or misspelt words and then translates. It isn't allowed to add or remove symptoms, and a fix that changes the length too much is rejected. The patient sees the corrected Bangla ("We heard…") and the Bangla read-back, and confirms both before any prediction. If the clean-up fails, the plain translation is used.

**Privacy:** with this on, the text being translated is sent to the LLM provider.
