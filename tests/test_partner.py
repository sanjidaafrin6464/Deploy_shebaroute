"""Partner hospital inbox: access code, consent-only summaries, decisions reaching the patient."""
import csv
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient
from backend.app.config import ROOT, Settings
from backend.app.main import create_app
from backend.app.services.appointments import FIELDS, LEGACY_FIELDS

CODE = "test-partner-code"


class PartnerInboxTests(unittest.TestCase):
    def setUp(self, code=CODE):
        self.temp = tempfile.TemporaryDirectory()
        self.data = Path(self.temp.name) / "data"
        self.data.mkdir()
        for name in ("demo_doctors.csv", "provided_model_labels.json"):
            shutil.copy(ROOT / "backend/data" / name, self.data / name)
        model = Path(self.temp.name) / "model"; model.mkdir()
        settings = replace(Settings.from_env(), load_models=False, model_dir=model, data_dir=self.data,
                           google_places_api_key="", google_maps_browser_key="", partner_access_code=code,
                           appointments_mode="csv")
        self.context = TestClient(create_app(settings))
        self.client = self.context.__enter__()

    def tearDown(self):
        self.context.__exit__(None, None, None)
        self.temp.cleanup()

    def book(self, share=False, specialty="Cardiology"):
        doctor = self.client.get(f"/api/demo/doctors?specialty={specialty}").json()["doctors"][0]
        slot = next(s["starts_at"] for s in self.client.get(f'/api/demo/doctors/{doctor["doctor_id"]}/availability').json()["slots"] if s["available"])
        body = {"doctor_id": doctor["doctor_id"], "slot": slot, "patient_name": "Demo Patient",
                "phone": "01700000000", "demo_acknowledged": True}
        if share:
            body.update(share_summary=True, summary_en="I have had chest pain for two days.",
                        summary_bn="আমার দুই দিন ধরে বুকে ব্যথা হচ্ছে।", suggested_specialty="Cardiology", urgency="urgent")
        reply = self.client.post("/api/demo/appointments", json=body)
        self.assertEqual(reply.status_code, 201, reply.text)
        return reply.json()["appointment"]

    def inbox(self, code=CODE):
        return self.client.get("/api/partner/requests", headers={"X-Partner-Code": code})

    def test_access_code_is_required(self):
        self.assertEqual(self.client.get("/api/partner/requests").status_code, 401)
        self.assertEqual(self.inbox("wrong-code").status_code, 401)
        self.assertEqual(self.inbox().status_code, 200)

    def test_inbox_switched_off_without_a_code(self):
        self.tearDown(); self.setUp(code="")
        self.assertEqual(self.inbox("anything").status_code, 503)

    def test_summary_only_with_consent(self):
        self.book(share=False)
        self.book(share=True)
        rows = {r["shared_summary"]: r for r in self.inbox().json()["requests"]}
        self.assertEqual(rows[False]["summary_en"], "")
        self.assertEqual(rows[False]["urgency"], "")
        self.assertEqual(rows[True]["summary_bn"], "আমার দুই দিন ধরে বুকে ব্যথা হচ্ছে।")
        self.assertEqual(rows[True]["suggested_specialty"], "Cardiology")
        self.assertEqual(self.inbox().json()["counts"], {"new": 2, "urgent": 1, "confirmed_week": 0})
        with (self.data / "demo_appointments.csv").open(encoding="utf-8") as stream:
            stored = list(csv.DictReader(stream))
        self.assertEqual(sorted(r["shared_summary"] for r in stored), ["no", "yes"])
        self.assertNotIn("owner_hash", self.inbox().json()["requests"][0])

    def test_unknown_specialty_is_not_stored(self):
        doctor = self.client.get("/api/demo/doctors?specialty=Cardiology").json()["doctors"][0]
        slot = self.client.get(f'/api/demo/doctors/{doctor["doctor_id"]}/availability').json()["slots"][0]["starts_at"]
        self.client.post("/api/demo/appointments", json={"doctor_id": doctor["doctor_id"], "slot": slot, "patient_name": "Demo Patient",
                         "phone": "01700000000", "demo_acknowledged": True, "share_summary": True, "summary_en": "=HYPERLINK(1)",
                         "suggested_specialty": "Not a real label"})
        row = self.inbox().json()["requests"][0]
        self.assertEqual(row["suggested_specialty"], "")
        self.assertTrue(row["summary_en"].startswith("'="))  # never read as a spreadsheet formula

    def test_decision_reaches_the_patient(self):
        appointment = self.book(share=True)
        reply = self.client.post(f'/api/partner/requests/{appointment["appointment_id"]}/confirm', headers={"X-Partner-Code": CODE})
        self.assertEqual(reply.status_code, 200, reply.text)
        mine = self.client.get("/api/demo/appointments/my").json()["appointments"]
        self.assertEqual(mine[0]["status"], "confirmed")
        self.assertEqual(self.inbox().json()["counts"]["confirmed_week"], 1)
        self.assertEqual(self.client.post(f'/api/partner/requests/{appointment["appointment_id"]}/confirm', headers={"X-Partner-Code": "nope"}).status_code, 401)
        self.assertEqual(self.client.post(f'/api/partner/requests/{appointment["appointment_id"]}/maybe', headers={"X-Partner-Code": CODE}).status_code, 422)

    def test_cancelled_request_cannot_be_confirmed(self):
        appointment = self.book()
        self.client.post(f'/api/demo/appointments/{appointment["appointment_id"]}/cancel')
        reply = self.client.post(f'/api/partner/requests/{appointment["appointment_id"]}/confirm', headers={"X-Partner-Code": CODE})
        self.assertEqual(reply.status_code, 409)

    def test_old_booking_file_is_upgraded(self):
        path = self.data / "demo_appointments.csv"
        with path.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=LEGACY_FIELDS); writer.writeheader()
            writer.writerow({f: "x" for f in LEGACY_FIELDS} | {"status": "requested", "slot": "2026-12-01T10:00:00+06:00",
                                                                 "created_at": "2026-11-18T10:00:00+06:00", "updated_at": "2026-11-18T10:00:00+06:00"})
        self.assertEqual(len(self.inbox().json()["requests"]), 1)
        with path.open(encoding="utf-8") as stream:
            self.assertEqual(csv.DictReader(stream).fieldnames, FIELDS)

    def test_partner_page_is_served(self):
        page = self.client.get("/partner")
        self.assertEqual(page.status_code, 200)
        self.assertIn("partner-code", page.text)


if __name__ == "__main__":
    unittest.main()
