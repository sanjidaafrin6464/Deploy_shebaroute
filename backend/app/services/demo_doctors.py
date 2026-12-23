import csv
import json
import re
from collections import Counter
from pathlib import Path
from ..errors import ServiceError
from ..labels import labels_from_config, public_label, public_labels

DEMO_NOTICE = "DEMO DATA. All doctor profiles, qualifications, affiliations, addresses and stored coordinates are fictional."


class DemoDoctors:
    def __init__(self, data_dir: Path, model_dir: Path):
        self.data_dir, self.model_dir = data_dir, model_dir
        self.items = {}
        self.error = None
        self.label_source = "unavailable"
        self.label_provider = None
        try:
            config_path = model_dir / "config.json"
            self.verified = config_path.is_file()
            if not self.verified:
                config_path = data_dir / "provided_model_labels.json"
            mapping = public_labels(labels_from_config(config_path))
            self.labels = list(mapping.values())
            self.label_source = "trained_model_config" if self.verified else "user_provided_unverified"
            with (data_dir / "demo_doctors.csv").open(encoding="utf-8", newline="") as stream:
                for row in csv.DictReader(stream):
                    if row["doctor_id"] in self.items or not row["doctor_id"].startswith("demo-") or not row["doctor_name"].startswith("Dr. "):
                        raise ValueError("Duplicate ID or profile missing its demo identity.")
                    row["years_of_experience"] = int(row["years_of_experience"])
                    row["consultation_fee"] = int(row["consultation_fee"])
                    if not (0 <= row["years_of_experience"] <= 80 and 0 <= row["consultation_fee"] <= 100000):
                        raise ValueError("Invalid demo experience or fee.")
                    row["latitude"], row["longitude"] = float(row["latitude"]), float(row["longitude"])
                    if not (20 <= row["latitude"] <= 27 and 88 <= row["longitude"] <= 93):
                        raise ValueError("Demo location is outside the configured Bangladesh region.")
                    if not row["fictional_hospital_name"].startswith("DEMO "):
                        raise ValueError("Fictional affiliations must be visibly marked DEMO.")
                    schedule = json.loads(row["availability"])
                    if not schedule["times"] or not schedule["weekdays"]:
                        raise ValueError("Empty demo schedule.")
                    from datetime import time
                    for value in schedule["times"]:
                        if not isinstance(value, str) or not re.fullmatch(r"\d{2}:\d{2}", value):
                            raise ValueError("Demo times must use HH:MM format.")
                        time.fromisoformat(value)
                    if any(day not in range(7) for day in schedule["weekdays"]):
                        raise ValueError("Invalid weekday.")
                    row["availability"] = schedule
                    row.update(is_demo=True, demo_notice=DEMO_NOTICE)
                    self.items[row["doctor_id"]] = row
            counts = Counter(row["specialty"] for row in self.items.values())
            if set(counts) != set(self.labels) or any(counts[label] < 5 for label in self.labels):
                raise ValueError("The CSV must contain at least five profiles for every actual model specialty, with no extra specialties. Reseed from the model config.")
        except (OSError, ValueError, KeyError, TypeError, csv.Error) as error:
            self.items = {}
            self.error = str(error)

    def require(self):
        if self.label_provider is not None:
            mapping = public_labels(self.label_provider())
            actual = list(mapping.values())
            counts = Counter(row["specialty"] for row in self.items.values())
            if set(counts) != set(actual) or any(counts[label] < 5 for label in actual):
                raise ServiceError("Demo CSV labels do not match the loaded trained model. Run scripts/sync_hosted_catalogue.py and redeploy.", "demo_catalogue_mismatch", 503)
            self.labels, self.verified, self.label_source = actual, True, "hf_saved_model_config"
        if self.error:
            raise ServiceError("Demo catalogue unavailable: " + self.error, "demo_catalogue_unavailable", 503)

    def health(self):
        return {"status": "error" if self.error else "ready", "doctor_count": len(self.items),
                "label_source": self.label_source, "message": self.error or DEMO_NOTICE}

    def listing(self, specialty=None):
        self.require()
        specialty = public_label(specialty)
        if specialty is not None and specialty not in self.labels:
            raise ServiceError("This specialty is not in the saved label mapping. Check the model and reseed the CSV.")
        return {"doctors": [row for row in self.items.values() if specialty is None or row["specialty"] == specialty],
                "specialties": self.labels, "is_demo": True, "notice": DEMO_NOTICE,
                "label_source": self.label_source}

    def get(self, doctor_id):
        self.require()
        if doctor_id not in self.items:
            raise ServiceError("Demo doctor not found.", "doctor_not_found", 404)
        return self.items[doctor_id]
