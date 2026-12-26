"""Voice clips for the call agent.

    python scripts/make_call_clips.py                       # only write the list of lines
    python scripts/make_call_clips.py --voice DIR           # make a clip for each missing file
    python scripts/make_call_clips.py --voice DIR --all     # remake every clip (overwrites recordings!)

DIR is the unpacked neural voice "vits-coqui-bn-custom_female" (Apache 2.0, by @mobassir94) from
https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models . Needs `pip install sherpa-onnx numpy` and ffmpeg.
To use a person's voice, save a recording as frontend/audio/bn/<clip_id>.mp3 (ids in recording_list.csv).
"""
import argparse
import csv
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.agent import phrases  # noqa: E402
from backend.app.agent.catalogue import Places, Questions, Symptoms  # noqa: E402
from backend.app.services.appointments import DemoAppointments  # noqa: E402
from backend.app.services.demo_doctors import DemoDoctors  # noqa: E402

DATA, OUT = ROOT / "backend" / "data", ROOT / "frontend" / "audio" / "bn"


def all_parts() -> dict:
    """Every clip id the agent can use, with its text."""
    doctors = list(DemoDoctors(DATA, Path("/no-model")).items.values())
    places = Places(DATA)
    places.add_doctor_areas(doctors)
    parts = phrases.fixed(*phrases.FIXED)
    parts += [phrases.part("symptom-" + i.replace("_", "-"), s["name_bn"], s["name_en"]) for i, s in Symptoms(DATA).items.items()]
    parts += [phrases.part("question-" + i, q["question_bn"], q["question_en"]) for i, q in Questions(DATA).items.items()]
    parts += [phrases.specialty(name) for name in phrases.SPECIALTY_BN if name != "Emergency Medicine"]
    for doctor in doctors:
        parts += phrases.doctor_name(doctor["doctor_name"]) + phrases.chamber(doctor, places.area_bn[doctor["area"]])
    for day in range(1, 32):
        parts.append(phrases.when(f"2027-01-{day:02d}T10:00:00+06:00")[0])
    for day in range(4, 11):
        parts.append(phrases.when(f"2027-01-{day:02d}T10:00:00+06:00")[1])
    for time in sorted({t for d in doctors for t in d["availability"]["times"]}):
        parts.append(phrases.when(f"2027-01-04T{time}:00+06:00")[2])
    most = max(len(d["availability"]["times"]) for d in doctors)
    parts += [phrases.part(f"number-{n}", phrases.bn_number(n), str(n)) for n in range(1, most + 1)]
    return {p["id"]: p for p in parts}


# The voice reads letters only: digits must be written as words, and ড় ঢ় as single letters.
# It reads য় as a hard "j" ("noj" for নয়), so য় is written as the vowel people actually say.
GLIDE = {"া": "আ", "ি": "ই", "ী": "ই", "ু": "উ", "ে": "এ", "ো": "ও", "": "এ"}
NUMBERS = ("শূন্য এক দুই তিন চার পাঁচ ছয় সাত আট নয় দশ এগারো বারো তেরো চৌদ্দ পনেরো ষোলো সতেরো আঠারো উনিশ বিশ একুশ বাইশ তেইশ চব্বিশ "
           "পঁচিশ ছাব্বিশ সাতাশ আটাশ ঊনত্রিশ ত্রিশ একত্রিশ").split()


def spoken(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = text.replace("৯৯৯", "নোএ নোএ নোএ")
    text = re.sub("[০-৯]+", lambda m: NUMBERS[int(m.group())], text)
    text = unicodedata.normalize("NFC", text)
    text = re.sub("\u09af\u09bc([ািীুেো]?)", lambda m: GLIDE[m.group(1)], text)
    text = re.sub(r"(?<!\S)নএ", "নোএ", text)  # the number nine
    for pair, letter in (("\u09a1\u09bc", "\u09dc"), ("\u09a2\u09bc", "\u09dd")):
        text = text.replace(pair, letter)
    return text if text[-1] in "।?" else text + "।"


def load_voice(folder: Path):
    import sherpa_onnx
    model = sherpa_onnx.OfflineTtsVitsModelConfig(model=str(folder / "model.onnx"), tokens=str(folder / "tokens.txt"))
    return sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(vits=model, num_threads=2)))


def synthesise(voice, text: str):
    """(samples, rate). Slightly slow, for a phone speaker."""
    import numpy
    audio = voice.generate(spoken(text), sid=0, speed=0.9)
    return numpy.asarray(audio.samples, dtype="float32"), audio.sample_rate


def save(samples, rate, target: Path):
    """Trims silence at both ends and evens out the loudness, so joined clips flow."""
    trim = "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.04"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "f32le", "-ar", str(rate), "-ac", "1", "-i", "-",
                    "-af", f"{trim},areverse,{trim},areverse,loudnorm=I=-16:TP=-1.5,apad=pad_dur=0.12", "-ar", "22050", "-b:a", "40k", str(target)],
                   input=samples.tobytes(), check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--voice", type=Path)
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    parts = all_parts()
    with (OUT / "recording_list.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["clip_id", "bangla", "english"])
        writer.writerows([p["id"], p["bn"], p["en"]] for p in parts.values())
    print(f"{len(parts)} clips listed in {OUT / 'recording_list.csv'}")
    if args.voice:
        voice = load_voice(args.voice)
        todo = [p for p in parts.values() if args.all or not (OUT / f"{p['id']}.mp3").exists()]
        for p in todo:
            save(*synthesise(voice, p["bn"]), OUT / f"{p['id']}.mp3")
        print(len(todo), "clips made")
