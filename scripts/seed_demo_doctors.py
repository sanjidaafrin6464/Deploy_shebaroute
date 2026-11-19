"""Generate fictional profiles using saved labels, never a hardcoded specialty list."""
import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.labels import labels_from_config

AREAS = [
    ("Dhanmondi", "Road 8/A", 23.7465, 90.3760),
    ("Uttara", "Sector 7", 23.8759, 90.3795),
    ("Mirpur", "Section 10", 23.8070, 90.3686),
    ("Mohammadpur", "Tajmahal Road", 23.7660, 90.3580),
    ("Gulshan", "Gulshan 2", 23.7930, 90.4140),
    ("Banani", "Road 11", 23.7930, 90.4040),
    ("Bashundhara R/A", "Block D", 23.8190, 90.4380),
    ("Badda", "Link Road", 23.7800, 90.4260),
    ("Malibagh", "Chowdhury Para", 23.7510, 90.4150),
    ("Khilgaon", "Taltola", 23.7520, 90.4260),
    ("Wari", "Rankin Street", 23.7180, 90.4170),
    ("Lalmatia", "Block C", 23.7550, 90.3650),
    ("Banasree", "Block B", 23.7620, 90.4400),
    ("Shyamoli", "Ring Road", 23.7740, 90.3650),
    ("Panthapath", "West Panthapath", 23.7520, 90.3870)
]
MALE_NAMES = ("Arif", "Mahmud", "Tanvir", "Farhan", "Shafiq", "Rashed", "Imran", "Nafis", "Sajid", "Adnan", "Tariq", "Fahim", "Shahriar", "Ashiq", "Saif")
FEMALE_NAMES = ("Nusrat", "Tasnim", "Farzana", "Samira", "Nabila", "Nafisa", "Sadia", "Tahmina", "Ayesha", "Fariha", "Rumana", "Tanjina", "Sabrina", "Maliha", "Sanjida")


def fictional_name(ordinal):
    # Invented combinations only; no identities or real provider records are used.
    group = ordinal // 2
    if ordinal % 2 == 0:
        first, middle, last = MALE_NAMES, ("Hasan", "Mahmud", "Ahmed", "Hossain", "Rahman"), ("Raihan", "Nabil", "Fahim", "Sajid", "Rafiq")
    else:
        first, middle, last = FEMALE_NAMES, ("Jahan", "Sultana", "Akter", "Tasnim", "Islam"), ("Nawar", "Laboni", "Anika", "Raisa", "Nishat")
    if group >= len(first) * len(middle) * len(last):
        raise ValueError("Requested catalogue exceeds the unique fictional-name combinations.")
    return f"Dr. {first[group % len(first)]} {middle[(group // len(first)) % len(middle)]} {last[group // (len(first)*len(middle))]}"
FIELDS = ["doctor_id", "doctor_name", "specialty", "qualification", "years_of_experience",
          "consultation_fee", "fictional_hospital_name", "fictional_hospital_address", "city", "area",
          "latitude", "longitude", "availability"]


def generate(config_path, output_dir, per_specialty=5, force=False, provided=False):
    mapping = labels_from_config(config_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    destination = output_dir / "demo_doctors.csv"
    if destination.exists() and not force:
        raise ValueError("demo_doctors.csv already exists. Use --force only to replace the demo catalogue. Appointment rows are never deleted.")
    if per_specialty < 5:
        raise ValueError("Generate at least five doctors per specialty.")
    # IDs depend on the label string, so adding/reordering labels does not remap bookings.
    rows = []
    for label_id, specialty in mapping.items():
        for index in range(per_specialty):
            ordinal = label_id * per_specialty + index
            area, road, lat, lng = AREAS[ordinal % len(AREAS)]
            city = "Dhaka"
            tag = hashlib.sha256(specialty.encode()).hexdigest()[:12] + f"-{index+1:02d}"
            rows.append({
                "doctor_id": "demo-" + tag, "doctor_name": fictional_name(ordinal),
                "specialty": specialty, "qualification": f"MBBS; postgraduate training in {specialty} (fictional)",
                "years_of_experience": 4 + ordinal % 22, "consultation_fee": 500 + (ordinal % 13) * 100,
                "fictional_hospital_name": f"DEMO {['Shapla','Meghna','Padma','Shiuli','Bokul'][index % 5]} Medical Chambers — {area}",
                "fictional_hospital_address": f"Demo Chamber {201 + ordinal}, Fictional Medical Plaza, {road}, {area}, Dhaka (fictional address)",
                "city": city, "area": area, "latitude": round(lat + .001 * ((ordinal % 5) - 2), 6),
                "longitude": round(lng + .001 * ((ordinal % 7) - 3), 6),
                "availability": json.dumps({"weekdays": [0, 1, 2, 3, 4, 5],
                                            "times": ["10:00", "10:30", "11:00", "17:00", "17:30"]})
            })
    assert len({r['doctor_id'] for r in rows}) == len(rows)
    assert len({r['doctor_name'] for r in rows}) == len(rows)
    with destination.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    (output_dir / "demo_seed_metadata.json").write_text(json.dumps({
        "is_demo": True, "doctor_count": len(rows), "specialty_count": len(mapping),
        "id2label": mapping, "label_source": "user_provided" if provided else "trained_model_config",
        "config_sha256": hashlib.sha256(Path(config_path).read_bytes()).hexdigest(),
        "notice": "All doctors, qualifications, affiliations, street addresses and stored coordinates are fictional. No real appointments."
    }, indent=2), encoding="utf-8")
    print(f"Wrote {len(rows)} DEMO doctors across {len(mapping)} specialties: {destination}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, default=ROOT / "backend/models/speciality_biomedbert")
    parser.add_argument("--labels-file", type=Path, help="Explicit provisional metadata only, when the real config is unavailable.")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "backend/data")
    parser.add_argument("--per-specialty", type=int, default=5)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    actual = args.model_dir / "config.json"
    config = actual if actual.is_file() else args.labels_file
    if config is None:
        parser.error("The trained model config.json is missing. Install it first, or explicitly supply --labels-file for a provisional demo.")
    try:
        generate(config, args.output_dir, args.per_specialty, args.force, provided=config != actual)
    except (ValueError, OSError) as error:
        parser.exit(1, f"Cannot seed demo data: {error}\n")
