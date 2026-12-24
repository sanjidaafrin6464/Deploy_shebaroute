"""Recording sheet and placeholder voice for the call agent.

    python scripts/make_call_clips.py                 # write frontend/audio/bn/recording_list.csv
    python scripts/make_call_clips.py --placeholders  # also make a synthetic clip for each missing file

Placeholders need espeak-ng and ffmpeg. They sound robotic and exist so the demo is not silent.
To replace one, save a recording as frontend/audio/bn/<clip_id>.mp3 (the ids are in the sheet).
"""
import argparse
import csv
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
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


def synthesise(part):
    target = OUT / f"{part['id']}.mp3"
    if target.exists():
        return 0
    with tempfile.TemporaryDirectory() as temp:
        wav = Path(temp) / "clip.wav"
        subprocess.run(["espeak-ng", "-v", "bn", "-s", "135", "-w", str(wav), part["bn"]], check=True)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(wav), "-ac", "1", "-ar", "22050", "-b:a", "32k", str(target)], check=True)
    return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--placeholders", action="store_true")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    parts = all_parts()
    with (OUT / "recording_list.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["clip_id", "bangla", "english"])
        writer.writerows([p["id"], p["bn"], p["en"]] for p in parts.values())
    print(f"{len(parts)} clips listed in {OUT / 'recording_list.csv'}")
    if args.placeholders:
        with ThreadPoolExecutor(4) as pool:
            print(sum(pool.map(synthesise, parts.values())), "placeholder clips made")
