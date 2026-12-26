"""Contract tests use explicit HTTP fixtures; production never substitutes them."""
import csv
import json
import shutil
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from backend.app.config import ROOT, Settings
from backend.app.main import create_app
from backend.app.labels import labels_from_config, public_label, public_labels
from backend.app.services.demo_doctors import DemoDoctors
from backend.app.services.appointments import DemoAppointments
from backend.app.services.places import PlacesService
from backend.app.errors import ServiceError


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.data = Path(self.temp.name) / "data"
        self.data.mkdir()
        for name in ("demo_doctors.csv", "provided_model_labels.json"):
            shutil.copy(ROOT / "backend/data" / name, self.data / name)
        self.model = Path(self.temp.name) / "model"
        self.model.mkdir()
        self.settings = replace(Settings.from_env(), load_models=False, model_dir=self.model, data_dir=self.data,
                                google_places_api_key="", google_maps_browser_key="", appointments_mode="csv")
        self.app = create_app(self.settings)
        self.context = TestClient(self.app)
        self.client = self.context.__enter__()

    def tearDown(self):
        self.context.__exit__(None, None, None)
        self.temp.cleanup()

    def doctor_and_slot(self):
        row = self.client.get("/api/demo/doctors?specialty=Urology").json()["doctors"][0]
        slots = self.client.get(f'/api/demo/doctors/{row["doctor_id"]}/availability').json()["slots"]
        return row, slots[0]["starts_at"]

    def payload(self, doctor, slot):
        return {"doctor_id": doctor["doctor_id"], "slot": slot, "patient_name": "Demo Patient",
                "phone": "01700000000", "demo_acknowledged": True}

    def test_catalogue_real_labels_and_unique_fictional_profiles(self):
        data = self.client.get("/api/demo/doctors").json()
        mapping = labels_from_config(self.data / "provided_model_labels.json")
        expected = 15 * len(mapping)  # one doctor per specialty in each of the 15 demo areas
        self.assertEqual(len(data["doctors"]), expected)
        self.assertEqual(set(data["specialties"]), set(public_labels(mapping).values()))
        self.assertEqual(len({d["doctor_name"] for d in data["doctors"]}), expected)
        self.assertTrue(all(d["city"] == "Dhaka" for d in data["doctors"]))
        self.assertTrue(all("Dhaka" in d["fictional_hospital_address"] for d in data["doctors"]))
        self.assertTrue(all(not d["doctor_name"].startswith("Dr. Demo") for d in data["doctors"]))
        self.assertTrue(all(d["fictional_hospital_name"].startswith("DEMO ") for d in data["doctors"]))
        for specialty in mapping.values():
            rows = self.client.get("/api/demo/doctors", params={"specialty": specialty}).json()["doctors"]
            self.assertEqual(len(rows), 15)  # the model's own label (Emergency Medicine) also finds General Medicine
            self.assertTrue(all(d["is_demo"] and d["specialty"] == public_label(specialty) for d in rows))
        self.assertEqual(self.client.get("/api/demo/doctors?specialty=not-a-label").status_code, 422)
        self.assertEqual(self.client.get("/api/demo/doctors/does-not-exist").status_code, 404)

    def test_csv_persistence_session_isolation_cancel_and_rebook(self):
        doctor, slot = self.doctor_and_slot()
        payload = self.payload(doctor, slot)
        result = self.client.post("/api/demo/appointments", json=payload)
        self.assertEqual(result.status_code, 201, result.text)
        appointment = result.json()["appointment"]
        self.assertEqual(appointment["status"], "requested")
        self.assertNotIn("owner_hash", appointment)
        self.assertIn("HttpOnly", result.headers["set-cookie"])
        with (self.data / "demo_appointments.csv").open() as stream:
            stored = list(csv.DictReader(stream))
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["phone"], "01700000000")
        self.assertNotIn(self.client.cookies.get("careroute_demo_session"), str(stored))
        self.assertEqual(len(self.client.get("/api/demo/appointments/my").json()["appointments"]), 1)
        with TestClient(self.app) as stranger:
            self.assertEqual(stranger.get("/api/demo/appointments/my").json()["appointments"], [])
            self.assertEqual(stranger.post(f'/api/demo/appointments/{appointment["appointment_id"]}/cancel').status_code, 404)
        self.assertEqual(self.client.post("/api/demo/appointments", json=payload).status_code, 409)
        result = self.client.post(f'/api/demo/appointments/{appointment["appointment_id"]}/cancel')
        self.assertEqual(result.json()["appointment"]["status"], "cancelled")
        self.assertEqual(self.client.post("/api/demo/appointments", json=payload).status_code, 201)
        # A fresh service instance reads the same file, proving restart persistence.
        fresh = DemoAppointments(self.data, self.app.state.demo_doctors)
        self.assertEqual(len(fresh.mine(self.client.cookies.get("careroute_demo_session"))["appointments"]), 2)

    def test_booking_validation_and_no_admin(self):
        doctor, slot = self.doctor_and_slot()
        payload = self.payload(doctor, slot)
        for key, value in [("slot", "2020-01-01T10:00:00+06:00"), ("phone", "no number"),
                           ("patient_name", "=HYPERLINK(1)"), ("demo_acknowledged", False)]:
            invalid = {**payload, key: value}
            self.assertEqual(self.client.post("/api/demo/appointments", json=invalid).status_code, 422)
        self.assertEqual(self.client.post("/api/demo/appointments", json=payload, headers={"Origin": "https://foreign.example"}).status_code, 403)
        self.assertEqual(self.client.get("/api/admin/appointments").status_code, 404)
        self.assertEqual(self.client.get("/assets/../backend/data/demo_appointments.csv").status_code, 404)

    def test_concurrent_requests_single_winner_across_service_instances(self):
        doctor, slot = self.doctor_and_slot()
        def book(index):
            service = DemoAppointments(self.data, self.app.state.demo_doctors)
            try:
                service.create(doctor["doctor_id"], slot, "Demo Patient", "01700000000", f"owner-{index}")
                return 201
            except ServiceError as error:
                return error.status
        with ThreadPoolExecutor(max_workers=8) as pool:
            codes = list(pool.map(book, range(16)))
        self.assertEqual(codes.count(201), 1)
        self.assertEqual(codes.count(409), 15)
        with (self.data / "demo_appointments.csv").open() as stream:
            self.assertEqual(len(list(csv.DictReader(stream))), 1)

    def test_missing_places_key_and_radius_validation(self):
        for radius in (2, 5, 10, 25):
            reply = self.client.get("/api/places/nearby", params={"latitude": 23.74, "longitude": 90.37, "radius_km": radius})
            self.assertEqual(reply.status_code, 503, reply.text)
            self.assertNotIn("places", reply.json())
        self.assertEqual(self.client.get("/api/places/nearby?latitude=100&longitude=90&radius_km=5").status_code, 422)
        self.assertEqual(self.client.get("/api/places/nearby?latitude=23&longitude=90&radius_km=3").status_code, 422)
        self.assertEqual(self.client.get("/api/places/nearby?latitude=nan&longitude=90").status_code, 422)
        self.assertNotIn("google_places_api_key", self.client.get("/api/public-config").json())
        self.assertEqual(self.client.get("/api/places/locations", params={"q": "   "}).status_code, 422)

    def test_google_new_api_http_contract_and_no_fixture_fallback(self):
        seen = []
        def upstream(request):
            seen.append(request)
            if request.url.path.endswith("searchNearby"):
                body = json.loads(request.content)
                self.assertEqual(body["locationRestriction"]["circle"]["radius"], 5000)
                self.assertIn("medical_clinic", body["includedTypes"])
                self.assertIn("places.nationalPhoneNumber", request.headers["X-Goog-FieldMask"])
            # This is an explicitly named transport fixture, never a production facility.
            fixture = {"id": "http-contract-fixture", "displayName": {"text": "TEST FIXTURE ONLY"},
                       "location": {"latitude": 23.75, "longitude": 90.37}, "formattedAddress": "Fixture address"}
            return httpx.Response(200, json={"places": [fixture]} if request.method == "POST" else fixture)
        with httpx.Client(transport=httpx.MockTransport(upstream)) as client:
            self.app.state.places = PlacesService("test-key", client)
            response = self.client.get("/api/places/nearby?latitude=23.74&longitude=90.37&radius_km=5")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["source"], "Google Places API (New)")
            place = response.json()["places"][0]
            self.assertGreater(place["distance_km"], 1)
            self.assertIsNone(place["rating"])
            self.assertIn("destination_place_id", place["directions_url"])
            self.assertEqual(self.client.get("/api/places/locations?q=Dhanmondi").status_code, 200)
            self.assertEqual(self.client.get("/api/places/http-contract-fixture").status_code, 200)
        with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(403))) as client:
            self.app.state.places = PlacesService("rejected-test-key", client)
            response = self.client.get("/api/places/nearby?latitude=23.74&longitude=90.37&radius_km=5")
            self.assertEqual(response.status_code, 503)
            self.assertNotIn("places", response.json())

    def test_specialty_search_uses_text_query_and_drops_far_results(self):
        bodies = []
        def upstream(request):
            self.assertTrue(request.url.path.endswith("searchText"))
            bodies.append(json.loads(request.content))
            near = {"id": "near-fixture", "displayName": {"text": "TEST FIXTURE NEAR"}, "location": {"latitude": 23.75, "longitude": 90.37},
                    "currentOpeningHours": {"openNow": True}}
            far = {"id": "far-fixture", "displayName": {"text": "TEST FIXTURE FAR"}, "location": {"latitude": 24.5, "longitude": 91.0}}
            return httpx.Response(200, json={"places": [far, near]})
        with httpx.Client(transport=httpx.MockTransport(upstream)) as client:
            self.app.state.places = PlacesService("test-key", client)
            data = self.client.get("/api/places/nearby", params={"latitude": 23.74, "longitude": 90.37, "radius_km": 5,
                                                                  "specialty": "Cardiology"}).json()
        self.assertIn("cardiology", bodies[0]["textQuery"])
        self.assertEqual(bodies[0]["locationBias"]["circle"]["radius"], 5000)
        self.assertEqual(data["specialty"], "Cardiology")
        self.assertEqual([p["place_id"] for p in data["places"]], ["near-fixture"])
        self.assertTrue(data["places"][0]["open_now"])

    def test_unknown_specialty_falls_back_to_all_nearby_care(self):
        def upstream(request):
            self.assertTrue(request.url.path.endswith("searchNearby"))
            return httpx.Response(200, json={"places": []})
        with httpx.Client(transport=httpx.MockTransport(upstream)) as client:
            self.app.state.places = PlacesService("test-key", client)
            data = self.client.get("/api/places/nearby", params={"latitude": 23.74, "longitude": 90.37, "radius_km": 5,
                                                                  "specialty": "Astrology"}).json()
        self.assertIsNone(data["specialty"])

    def test_actual_config_takes_precedence_and_mismatch_is_rejected(self):
        config = json.loads((self.data / "provided_model_labels.json").read_text())
        (self.model / "config.json").write_text(json.dumps(config))
        self.assertEqual(DemoDoctors(self.data, self.model).health()["label_source"], "trained_model_config")
        config["id2label"]["0"] = "DIFFERENT ACTUAL LABEL"
        (self.model / "config.json").write_text(json.dumps(config))
        catalogue = DemoDoctors(self.data, self.model)
        self.assertEqual(catalogue.health()["status"], "error")
        with self.assertRaises(ServiceError):
            catalogue.listing()


if __name__ == "__main__":
    unittest.main()
