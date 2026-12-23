"""Generate fictional profiles using saved labels, never a hardcoded specialty list."""
import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.labels import labels_from_config, public_label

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


CHAMBERS = ("Shapla", "Meghna", "Padma", "Shiuli", "Bokul", "Kadam", "Jamuna", "Karnaphuli", "Krishnochura", "Hasnahena")
# Python weekdays (0 = Monday). Bangladesh: Friday (4) is the weekly holiday.
WEEKS = ([5, 6, 0, 1, 2, 3], [5, 6, 0, 2, 3], [6, 0, 1, 2, 3], [5, 6, 1, 2, 3, 4], [5, 0, 1, 2, 3])
TIMES = (["10:00", "10:30", "11:00", "17:00", "17:30"],
         ["09:00", "09:30", "10:00", "10:30", "11:00"],
         ["16:00", "16:30", "17:00", "18:00", "19:00", "19:30"],
         ["11:00", "11:30", "12:00", "18:30", "19:00", "20:00"],
         ["18:00", "18:30", "19:00", "19:30", "20:00", "20:30", "21:00"])
LEGACY_PER_SPECIALTY = 5  # the first five per specialty keep the IDs, names and areas of the original catalogue


def generate(config_path, output_dir, per_specialty=len(AREAS), force=False, provided=False):
    mapping = labels_from_config(config_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    destination = output_dir / "demo_doctors.csv"
    if destination.exists() and not force:
        raise ValueError("demo_doctors.csv already exists. Use --force only to replace the demo catalogue. Appointment rows are never deleted.")
    if not LEGACY_PER_SPECIALTY <= per_specialty <= len(AREAS):
        raise ValueError(f"Generate between {LEGACY_PER_SPECIALTY} and {len(AREAS)} doctors per specialty (one per area).")
    rows = []
    extra = 0
    for label_id, label in mapping.items():
        specialty = public_label(label)  # what patients see, e.g. General Medicine
        legacy_areas = [(label_id * LEGACY_PER_SPECIALTY + i) % len(AREAS) for i in range(LEGACY_PER_SPECIALTY)]
        other_areas = [a for a in range(len(AREAS)) if a not in legacy_areas]
        for index in range(per_specialty):
            if index < LEGACY_PER_SPECIALTY:
                ordinal = label_id * LEGACY_PER_SPECIALTY + index
                area_index, chamber = legacy_areas[index], CHAMBERS[index % 5]
            else:
                ordinal = len(mapping) * LEGACY_PER_SPECIALTY + extra
                extra += 1
                area_index, chamber = other_areas[index - LEGACY_PER_SPECIALTY], CHAMBERS[(index + label_id) % len(CHAMBERS)]
            area, road, lat, lng = AREAS[area_index]
            # IDs come from the model's own label, so renaming what patients see never remaps bookings.
            tag = hashlib.sha256(label.encode()).hexdigest()[:12] + f"-{index+1:02d}"
            rows.append({
                "doctor_id": "demo-" + tag, "doctor_name": fictional_name(ordinal),
                "specialty": specialty, "qualification": f"MBBS; postgraduate training in {specialty} (fictional)",
                "years_of_experience": 4 + ordinal % 22, "consultation_fee": 500 + (ordinal % 13) * 100,
                "fictional_hospital_name": f"DEMO {chamber} Medical Chambers — {area}",
                "fictional_hospital_address": f"Demo Chamber {201 + ordinal}, Fictional Medical Plaza, {road}, {area}, Dhaka (fictional address)",
                "city": "Dhaka", "area": area, "latitude": round(lat + .001 * ((ordinal % 5) - 2), 6),
                "longitude": round(lng + .001 * ((ordinal % 7) - 3), 6),
                # Original doctors keep their times; everyone now works Saturday to Thursday at least in part.
                "availability": json.dumps({"weekdays": WEEKS[0], "times": TIMES[0]} if index < LEGACY_PER_SPECIALTY
                                           else {"weekdays": WEEKS[ordinal % len(WEEKS)], "times": TIMES[(ordinal * 3) % len(TIMES)]})
            })
    assert len({r['doctor_id'] for r in rows}) == len(rows)
    assert len({r['doctor_name'] for r in rows}) == len(rows)
    with destination.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    metadata_path = output_dir / "demo_seed_metadata.json"
    source = "user_provided" if provided else "trained_model_config"
    digest = hashlib.sha256(Path(config_path).read_bytes()).hexdigest()
    if provided and metadata_path.exists():
        # Same labels as an earlier seed from the trained config: keep that provenance.
        earlier = json.loads(metadata_path.read_text(encoding="utf-8"))
        if earlier.get("id2label") == {str(k): v for k, v in mapping.items()}:
            source, digest = earlier.get("label_source", source), earlier.get("config_sha256", digest)
    metadata_path.write_text(json.dumps({
        "is_demo": True, "doctor_count": len(rows), "specialty_count": len(mapping),
        "id2label": mapping, "public_names": {label: public_label(label) for label in mapping.values() if public_label(label) != label},
        "label_source": source, "config_sha256": digest,
        "notice": "All doctors, qualifications, affiliations, street addresses and stored coordinates are fictional. No real appointments."
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {len(rows)} DEMO doctors across {len(mapping)} specialties: {destination}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, default=ROOT / "backend/models/speciality_biomedbert")
    parser.add_argument("--labels-file", type=Path, help="Explicit provisional metadata only, when the real config is unavailable.")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "backend/data")
    parser.add_argument("--per-specialty", type=int, default=len(AREAS))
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
