import threading
from ..errors import ServiceError
from ..text import clean_text, english_script_check


# Steers the Bangla pass to Bangla letters and everyday symptom spelling.
BANGLA_HINT = "মাথা ব্যথা করছে, জ্বর, কাশি, পেটে ব্যথা, বুকে ব্যথা, শ্বাসকষ্ট, বমি, দুর্বল লাগে।"


def decode_bounded_audio(path: str, max_seconds: int):
    import av
    import numpy as np
    rate = 16000
    blocks, samples = [], 0
    try:
        with av.open(path) as container:
            if not container.streams.audio:
                raise ServiceError("This file has no audio track.", "invalid_audio", 400)
            stream = container.streams.audio[0]
            if stream.duration is not None and float(stream.duration * stream.time_base) > max_seconds + 1:
                raise ServiceError(f"Please use audio shorter than {max_seconds} seconds.", "audio_too_long", 413)
            resampler = av.AudioResampler(format="s16", layout="mono", rate=rate)
            for frame in container.decode(stream):
                for converted in resampler.resample(frame):
                    block = converted.to_ndarray().reshape(-1)
                    samples += block.size
                    if samples > rate * max_seconds:
                        raise ServiceError(f"Please use audio shorter than {max_seconds} seconds.", "audio_too_long", 413)
                    blocks.append(block.astype(np.float32) / 32768.0)
            for converted in resampler.resample(None):
                block = converted.to_ndarray().reshape(-1)
                samples += block.size
                if samples > rate * max_seconds:
                    raise ServiceError("Audio duration limit exceeded.", "audio_too_long", 413)
                blocks.append(block.astype(np.float32) / 32768.0)
    except ServiceError:
        raise
    except Exception as error:
        raise ServiceError("This audio could not be decoded. Try a WAV, MP3, M4A or WebM recording.", "invalid_audio", 400) from error
    if not blocks or samples < rate * 0.4:
        raise ServiceError("The recording is empty or too short. Record a full symptom description.", "empty_audio")
    audio = np.concatenate(blocks)
    if float(np.sqrt(np.mean(audio ** 2))) < 0.002:
        raise ServiceError("The recording is silent or too quiet. Move closer to the microphone and try again.", "unclear_audio")
    return audio


class BanglaSpeechTranslator:
    """CPU-only Bangla audio to English; typed-text translation stays separate."""
    def __init__(self, model_name: str, device: str, compute_type: str, max_seconds: int, cpu_threads: int = 4):
        from faster_whisper import WhisperModel
        if device != "cpu" or compute_type != "int8":
            raise ValueError("Speech translation runs on CPU with INT8 only.")
        if model_name.endswith(".en") or "turbo" in model_name.lower() or "distil" in model_name.lower():
            raise ValueError("Use a translation-capable multilingual Whisper checkpoint such as medium; English-only, distil and turbo checkpoints are not supported for this workflow.")
        self.model = WhisperModel(model_name, device="cpu", compute_type="int8", cpu_threads=cpu_threads, num_workers=1)
        self.max_seconds = max_seconds
        self.lock = threading.Lock()

    def _listen(self, audio, task: str, **options) -> str:
        """One Whisper pass: task "translate" gives English, "transcribe" gives the Bangla words."""
        segments, _ = self.model.transcribe(
            audio, language="bn", task=task, beam_size=5, temperature=0,
            vad_filter=True, condition_on_previous_text=False,
            vad_parameters={"min_silence_duration_ms": 500, "speech_pad_ms": 300},
            no_speech_threshold=0.6, log_prob_threshold=-1.0, compression_ratio_threshold=2.4, **options,
        )
        segments = list(segments)  # Consume while holding the lock: inference is lazy.
        # Never silently omit an uncertain spoken clause: dropping a negative
        # or a duration could materially change the symptom description.
        if any(s.text.strip() and (s.no_speech_prob >= 0.6 or s.avg_logprob <= -1.0) for s in segments):
            raise ServiceError("Part of the recording was unclear. Record again in a quiet place or type the Bangla description; no partial translation is used.", "unclear_audio")
        return clean_text(" ".join(segment.text for segment in segments))

    def _english(self, audio) -> str:
        english = self._listen(audio, "translate")
        if len(english) < 3:
            raise ServiceError("We could not understand enough speech. Try a clearer recording or type your symptoms.", "unclear_audio")
        english_script_check(english)
        return english

    def transcribe(self, path: str):
        if not self.lock.acquire(blocking=False):
            raise ServiceError("Speech recognition is busy. Please try again shortly.", "busy", 429)
        try:
            return self._english(decode_bounded_audio(path, self.max_seconds))
        finally:
            self.lock.release()

    def transcribe_both(self, path: str) -> dict:
        """For the call agent: English, plus the Bangla words so the urgent rules can check both.

        Any sample rate is accepted; 8 kHz phone audio is resampled to 16 kHz when decoded.
        One unclear pass leaves its text empty; only when both are unclear is the recording rejected.
        The Bangla matters most for safety: "বুকে ব্যথা" must be caught even if its translation fails."""
        if not self.lock.acquire(blocking=False):
            raise ServiceError("Speech recognition is busy. Please try again shortly.", "busy", 429)
        try:
            audio = decode_bounded_audio(path, self.max_seconds)
            failed = None
            try:
                english = self._english(audio)
            except ServiceError as error:
                english, failed = "", error
            try:
                # The length cap stops the model from repeating itself after the last word.
                limit = int(len(audio) / 16000 * 18) + 12
                bangla = self._listen(audio, "transcribe", initial_prompt=BANGLA_HINT, max_new_tokens=limit)
            except ServiceError:
                bangla = ""
            if bangla.strip("। ") and bangla.strip("। ") in BANGLA_HINT:
                bangla = "" if not english else bangla  # an echo of the hint on near-silence
            if failed and not bangla:
                raise failed
            return {"english": english, "bangla": bangla}
        finally:
            self.lock.release()
